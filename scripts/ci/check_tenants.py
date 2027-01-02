#!/usr/bin/env python3
"""Checks every tenant against the shape the platform admits applications in, and
against the app-gitops repository it points at.

Tenants are rendered from the chart in tenants/ — one file per application under
tenants/registry/ — and this reads the rendered output, which is what Argo CD
applies. The chart already refuses a malformed registry file (unknown key, wrong
file name, missing team); what is checked here is what the chart cannot see: the
app-gitops files each Application names, and claims across tenants.

A tenant that breaks one of these is accepted by Git and refused, or silently
wrong, in the cluster: the `apps` AppProject rejects a namespace outside app-*, a
values file that is not on the branch makes the Application fail to render, and a
route from a namespace without `gateway-access` is never attached by the gateway.

Per tenant (registry/<name>.yaml, rendered):
  - exactly one Namespace, named app-<x>, labelled into the ambient mesh;
  - Pod Security `restricted` enforced on it, and one ResourceQuota that fits every
    service at its largest — maxReplicas plus the surge pod. Plain manifests are not
    counted;
  - at least one Application, named like the Namespace or after it
    (<namespace>-<service>), in argocd, under `project: apps`, deploying to that
    Namespace in this cluster, with the resources finalizer (deleting the tenant
    deletes what it created) and automated sync;
  - every source from app-gitops, every valueFiles entry and manifests path present
    there at the source's targetRevision;
  - a chart source's releaseName is the one app-gitops' layout gives that values
    file — apps/<app>/values.yaml → <app>, apps/<app>/<svc>/values.yaml →
    <app>-<svc> — in namespace app-<app>; app-gitops' CI renders it under the same;
  - `gateway-access: "true"` on the Namespace when a values file sets a route.
Across tenants: no Namespace, Application or release claimed twice.

With --fits <name>, only the quota of that tenant, against the values files as they are
in the checkout, committed or not: scripts/workflows/fits-quota.sh.

Usage: scripts/ci/check_tenants.py <app-gitops checkout> <rendered tenants.yaml> [--fits <name>]
"""

import pathlib
import re
import subprocess
import sys

import yaml

APP_GITOPS = "https://github.com/gulinux86/app-gitops"
CHART_PATH = "charts/service"
NAMESPACE = re.compile(r"^app-[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
VALUES = re.compile(r"^\$values/(apps/([a-z0-9-]+)(?:/([a-z0-9-]+))?/values\.yaml)$")
FINALIZER = "resources-finalizer.argocd.argoproj.io"
IN_CLUSTER = "https://kubernetes.default.svc"
UNITS = {"m": 1e-3, "": 1, "k": 1e3, "M": 1e6, "G": 1e9, "Ki": 2**10, "Mi": 2**20, "Gi": 2**30}


def quantity(value):
    """A Kubernetes quantity (100m, 0.5, 256Mi) as a number."""
    match = re.match(r"^([0-9.]+)([a-zA-Z]*)$", str(value))
    if not match or match.group(2) not in UNITS:
        raise ValueError(f"not a quantity this check reads: {value!r}")
    return float(match.group(1)) * UNITS[match.group(2)]


def merged(defaults, own):
    """Helm's merge: maps key by key, anything else replaced."""
    if not isinstance(defaults, dict) or not isinstance(own, dict):
        return defaults if own is None else own
    return {k: merged(defaults.get(k), own.get(k)) for k in {**defaults, **own}}


def largest(values):
    """(cpu, memory, pods) a service asks for at maxReplicas, during a rollout."""
    scaling, requests = values["autoscaling"], values["resources"]["requests"]
    pods = (scaling["maxReplicas"] if scaling["enabled"] else values["replicas"]) + 1
    return quantity(requests["cpu"]) * pods, quantity(requests["memory"]) * pods, pods


class AppGitops:
    """Reads files from the app-gitops checkout at any revision a source names."""

    def __init__(self, path):
        self.path = path

    def _git(self, *args):
        return subprocess.run(["git", "-C", self.path, *args], capture_output=True, text=True, check=False)

    def _rev(self, revision):
        for candidate in (f"origin/{revision}", revision):
            if self._git("rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}").returncode == 0:
                return candidate
        return None

    def read(self, revision, path):
        rev = self._rev(revision)
        if rev is None:
            return None
        shown = self._git("show", f"{rev}:{path}")
        return shown.stdout if shown.returncode == 0 else None

    def has_yaml_under(self, revision, path):
        rev = self._rev(revision)
        if rev is None:
            return False
        listed = self._git("ls-tree", "--name-only", f"{rev}:{path}")
        return listed.returncode == 0 and any(n.endswith((".yaml", ".yml")) for n in listed.stdout.split())


def check_application(where, app, namespace, repo, errors, claims, needs):
    meta, spec = app.get("metadata") or {}, app.get("spec") or {}
    name = meta.get("name", "?")
    where = f"{where}: Application/{name}"

    if name != namespace and not name.startswith(f"{namespace}-"):
        errors.append(f"{where} — name it {namespace} or {namespace}-<service>")
    if meta.get("namespace") != "argocd":
        errors.append(f"{where} — metadata.namespace must be argocd")
    if spec.get("project") != "apps":
        errors.append(f"{where} — project must be apps (got {spec.get('project')!r})")
    if FINALIZER not in (meta.get("finalizers") or []):
        errors.append(f"{where} — missing finalizer {FINALIZER}: deleting the tenant would orphan its resources")
    destination = spec.get("destination") or {}
    if destination.get("namespace") != namespace:
        errors.append(f"{where} — destination.namespace must be {namespace}")
    if destination.get("server") != IN_CLUSTER:
        errors.append(f"{where} — destination.server must be {IN_CLUSTER}")
    automated = (spec.get("syncPolicy") or {}).get("automated") or {}
    if not (automated.get("prune") and automated.get("selfHeal")):
        errors.append(f"{where} — syncPolicy.automated needs prune and selfHeal, like every Application here")
    claims.setdefault(("Application", name), []).append(where)

    sources = spec.get("sources") or ([spec["source"]] if spec.get("source") else [])
    if not sources:
        errors.append(f"{where} — no source")
    refs = {s["ref"]: s for s in sources if s.get("ref")}
    routed = False

    for source in sources:
        url = (source.get("repoURL") or "").removesuffix(".git")
        revision = source.get("targetRevision") or "HEAD"
        if url != APP_GITOPS:
            errors.append(f"{where} — source {url!r} is not {APP_GITOPS}")
            continue
        if source.get("ref"):
            continue
        path = source.get("path", "")
        if path == CHART_PATH:
            helm = source.get("helm") or {}
            release = helm.get("releaseName")
            value_files = helm.get("valueFiles") or []
            if not value_files:
                errors.append(f"{where} — the chart source has no valueFiles")
            for entry in value_files:
                match = VALUES.match(entry)
                if not match:
                    errors.append(f"{where} — valueFiles entry {entry!r} is not $values/apps/<app>[/<svc>]/values.yaml")
                    continue
                file, app_name, service = match.groups()
                ref = refs.get("values")
                if ref is None:
                    errors.append(f"{where} — {entry} uses $values but no source has ref: values")
                    continue
                text = repo.read(ref.get("targetRevision") or "HEAD", file)
                if text is None:
                    errors.append(
                        f"{where} — {file} is not in app-gitops at {ref.get('targetRevision')!r}: "
                        "merge the application's values there first"
                    )
                    continue
                expected = f"{app_name}-{service}" if service else app_name
                if release != expected:
                    errors.append(f"{where} — releaseName must be {expected!r} for {file} (got {release!r})")
                if namespace != f"app-{app_name}":
                    errors.append(f"{where} — {file} belongs in namespace app-{app_name}, not {namespace}")
                values = yaml.safe_load(text) or {}
                if ((values.get("route") or {}).get("path")):
                    routed = True
                defaults = yaml.safe_load(repo.read(revision, f"{CHART_PATH}/values.yaml") or "") or {}
                try:
                    needs.append(largest(merged(defaults, values)))
                except (KeyError, TypeError, ValueError) as error:
                    errors.append(f"{where} — cannot size {file} against the quota: {error!r}")
            claims.setdefault(("release", namespace, release), []).append(where)
        elif path:
            # A tenant copied from another keeps that one's manifests path, which
            # exists — and would deploy the other application's objects here.
            own = f"apps/{namespace.removeprefix('app-')}/"
            if not path.startswith(own):
                errors.append(f"{where} — {path} is another application's; this tenant's manifests live under {own}")
            elif not repo.has_yaml_under(revision, path):
                errors.append(f"{where} — {path} has no manifests in app-gitops at {revision!r}")
        else:
            errors.append(f"{where} — a source with neither path nor ref")
    return routed


def check_quota(where, docs, needs, errors):
    quotas = [d for d in docs if d.get("kind") == "ResourceQuota"]
    if len(quotas) != 1:
        errors.append(f"{where} — needs exactly one ResourceQuota (found {len(quotas)})")
        return
    hard = quotas[0]["spec"]["hard"]
    for index, key in enumerate(("requests.cpu", "requests.memory", "pods")):
        need = sum(n[index] for n in needs)
        try:
            limit = quantity(hard[key])
        except ValueError as error:
            errors.append(f"{where} — quota {key}: {error}")
            continue
        if need > limit * (1 + 1e-9):  # 0.1 * 7 is a hair over 0.7
            shown = f"{need / 2**20:.0f}Mi" if key == "requests.memory" else f"{need:g}"
            errors.append(
                f"{where} — its services need {shown} of {key} at maxReplicas plus the surge pod, and the "
                f"quota is {hard[key]}: raise `quota:` here or lower them in app-gitops"
            )


def check_tenant(where, docs, repo, errors, claims):
    namespaces = [d for d in docs if d.get("kind") == "Namespace"]
    applications = [d for d in docs if d.get("kind") == "Application"]

    if len(namespaces) != 1:
        errors.append(f"{where} — needs exactly one Namespace (found {len(namespaces)})")
        return
    ns = namespaces[0].get("metadata") or {}
    namespace = ns.get("name", "")
    labels = ns.get("labels") or {}
    if not NAMESPACE.match(namespace):
        errors.append(f"{where} — Namespace {namespace!r} must be app-<name>: the apps project deploys nowhere else")
    if labels.get("istio.io/dataplane-mode") != "ambient":
        errors.append(f"{where} — Namespace needs istio.io/dataplane-mode: ambient")
    if labels.get("pod-security.kubernetes.io/enforce") != "restricted":
        errors.append(f"{where} — Namespace needs pod-security.kubernetes.io/enforce: restricted")
    claims.setdefault(("Namespace", namespace), []).append(where)

    for doc in docs:
        kind = doc.get("kind")
        if kind not in ("Namespace", "Application") and (doc.get("metadata") or {}).get("namespace") != namespace:
            errors.append(f"{where}: {kind}/{(doc.get('metadata') or {}).get('name')} — must be in namespace {namespace}")

    if not applications:
        errors.append(f"{where} — no Application")
    routed, needs = False, []
    for app in applications:
        routed |= check_application(where, app, namespace, repo, errors, claims, needs)
    check_quota(where, docs, needs, errors)
    if routed and labels.get("gateway-access") != "true":
        errors.append(f"{where} — a values file sets a route, so the Namespace needs gateway-access: \"true\"")


def tenant_of(doc):
    """The tenant namespace a rendered object belongs to."""
    if doc.get("kind") == "Namespace":
        return (doc.get("metadata") or {}).get("name", "")
    if doc.get("kind") == "Application":
        return ((doc.get("spec") or {}).get("destination") or {}).get("namespace", "")
    return (doc.get("metadata") or {}).get("namespace", "")


def fits(name, checkout, docs, errors):
    """The tenant's quota against the working tree of the checkout."""
    root = pathlib.Path(checkout)
    files = sorted((root / "apps" / name).glob("**/values.yaml"))
    if not files:
        errors.append(f"apps/{name}/ has no values.yaml")
        return
    defaults = yaml.safe_load((root / CHART_PATH / "values.yaml").read_text())
    needs = [largest(merged(defaults, yaml.safe_load(f.read_text()) or {})) for f in files]
    own = [d for d in docs if isinstance(d, dict) and tenant_of(d) == f"app-{name}"]
    check_quota(f"tenants/registry/{name}.yaml", own, needs, errors)


def report(summary, errors):
    for error in errors:
        print(f"::error::{error}")
    print(f"{summary}, {len(errors)} problem(s)")
    return 1 if errors else 0


def main():
    only = sys.argv[4] if len(sys.argv) == 5 and sys.argv[3] == "--fits" else None
    if len(sys.argv) != 3 and only is None:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    repo = AppGitops(sys.argv[1])
    rendered = pathlib.Path(sys.argv[2])
    errors, claims = [], {}
    if only:
        fits(only, sys.argv[1], yaml.safe_load_all(rendered.read_text()), errors)
        return report(f"{only} against its quota", errors)
    grouped = {}
    for doc in yaml.safe_load_all(rendered.read_text()):
        if isinstance(doc, dict):
            grouped.setdefault(tenant_of(doc), []).append(doc)
    tenants = sorted(grouped)
    for namespace in tenants:
        where = f"tenants/registry/{namespace.removeprefix('app-')}.yaml"
        print(f"== {where}")
        check_tenant(where, grouped[namespace], repo, errors, claims)
    for key, owners in claims.items():
        if len(owners) > 1:
            errors.append(f"{' '.join(str(k) for k in key)} is claimed by {len(owners)}: {', '.join(owners)}")
    return report(f"{len(tenants)} tenant(s)", errors)


if __name__ == "__main__":
    sys.exit(main())
