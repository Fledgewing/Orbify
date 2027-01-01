#!/usr/bin/env python3
"""Supply-chain rules for .github/ (docs/design/release-signing.md, AGENTS.md "Releases"):

1. Every action is pinned by a full commit SHA, or is a local ./ action.
2. Every checkout leaves no credentials behind (persist-credentials: false).
3. A job that runs a build tool (pio, gradlew) holds no write permission, no secret and no
   token: those jobs run upstream or dependency code.
4. Workflow-level permissions are read-only; only named jobs may write.

Plain text checks, no YAML library, so it runs anywhere: python3 tools/test/test-workflows.py
"""
import pathlib
import fnmatch
import hashlib
import json
import os
import subprocess
import tempfile
import textwrap
import re
import sys
import xml.etree.ElementTree as ET

root = pathlib.Path(__file__).resolve().parents[2]
files = sorted((root / ".github/workflows").glob("*.yml")) + sorted((root / ".github/actions").glob("*/action.yml"))
errors = []

PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}(\s+#.*)?$")
BUILD_TOOL = re.compile(r"(^|[\s;&|(])(pio run|\./gradlew)\b")
WRITE = re.compile(r"^\s+(contents|packages|id-token|attestations|actions|deployments|pull-requests|issues|statuses|checks):\s*write\b", re.M)


def jobs_of(text):
    """{job name: job text} for a workflow's top-level jobs."""
    m = re.search(r"^jobs:\n", text, re.M)
    if not m:
        return {}
    body = text[m.end():]
    parts = re.split(r"^  ([A-Za-z0-9_-]+):\s*$", body, flags=re.M)
    return {parts[i]: parts[i + 1] for i in range(1, len(parts) - 1, 2)}


# Even cancel-in-progress: false replaces a pending run in the same group.
# Restrict the accepted forms so the non-PR branch must be the run's own ID.
def run_unique_non_pr_group(group):
    return re.fullmatch(
        r"[A-Za-z0-9_-]+-\$\{\{ (?:github\.run_id|"
        r"github\.event_name == 'pull_request' && "
        r"format\('pr-\{0\}', github\.event\.pull_request\.number\) \|\| github\.run_id) \}\}",
        group,
    ) is not None


# Regression probes exercise the validator, including misleading uses of run_id.
_pr_group = "check-${{ github.event_name == 'pull_request' && format('pr-{0}', github.event.pull_request.number) || github.run_id }}"
assert run_unique_non_pr_group(_pr_group)
assert run_unique_non_pr_group("check-${{ github.run_id }}")
for _unsafe_group in (
    "check-${{ github.event.pull_request.number || github.ref }}",
    "check-${{ github.ref }}",
    "check-${{ github.event_name == 'pull_request' && github.run_id || github.ref }}",
    "check-${{ github.event_name == 'pull_request' && format('pr-{0}', github.event.pull_request.number) || github.ref }}",
    "check",
):
    assert not run_unique_non_pr_group(_unsafe_group), _unsafe_group


# Existing release/feed mutexes and legacy CI blocks retain their base behavior.
# They intentionally allow a newer pending run to replace an older one.
PRESERVED_CONCURRENCY = {
    ('android-feed.yml', ''): 'concurrency:\n  group: android-release-feed\n  cancel-in-progress: false\n',
    ('release.yml', ''): "concurrency:\n  group: release-${{ (github.event_name == 'workflow_dispatch' && !inputs.publish) && format('test-{0}', github.run_id) || (github.event.inputs.tag || github.ref_name) }}\n  cancel-in-progress: false\n",
    ('xteink.yml', 'feed'): '    concurrency:\n      group: xteink-feed\n      cancel-in-progress: false\n',
}


def concurrency_block(text):
    match = re.search(r"(?m)^([ ]*)concurrency:\n(?:\1  .*\n)+", text)
    return match.group() if match else None


for f in files:
    rel = f.relative_to(root)
    text = f.read_text()
    lines = text.splitlines()
    for n, line in enumerate(lines, 1):
        m = re.match(r"^\s*(?:-\s+)?uses:\s*(\S+(?:\s+#.*)?)\s*$", line)
        if not m:
            continue
        ref = m.group(1)
        if ref.startswith("./"):
            continue
        if not PINNED.match(ref):
            errors.append(f"{rel}:{n}: action not pinned by commit SHA: {ref}")
        if ref.startswith("actions/checkout@"):
            block = []
            for nxt in lines[n:]:
                if re.match(r"^\s*-\s", nxt) or (nxt.strip() and len(nxt) - len(nxt.lstrip()) <= len(line) - len(line.lstrip()) and not nxt.lstrip().startswith("with:")):
                    break
                block.append(nxt)
            if not any(re.match(r"^\s+persist-credentials:\s*false\s*$", b) for b in block):
                errors.append(f"{rel}:{n}: checkout without persist-credentials: false")

    if f.parent.name != "workflows":
        continue
    top = text.split("\njobs:", 1)[0]
    scopes = {"": top + "\n", **jobs_of(text)}
    for (workflow, job), expected in PRESERVED_CONCURRENCY.items():
        if f.name == workflow and concurrency_block(scopes.get(job, "")) != expected:
            errors.append(f"{rel}: existing concurrency for {job or 'workflow'} must stay serialized exactly as on base")
    # Only newly added PR-check blocks use run-unique non-PR groups. Release/feed
    # workflows and pre-existing CI blocks keep the mutexes pinned above.
    if ("\n  pull_request:" in top and f.name not in {"release.yml", "android-feed.yml"}
            and (f.name, "") not in PRESERVED_CONCURRENCY):
        group = re.search(r"^concurrency:\n  group: (.+)$", top, re.M)
        if not group or not run_unique_non_pr_group(group.group(1)):
            errors.append(f"{rel}: PR CI concurrency must use a run-unique group for non-PR events")
        if "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}" not in top:
            errors.append(f"{rel}: CI cancellation must be limited to pull_request events")
    top_perms = re.search(r"^permissions:\n((?:  .*\n)+)", top + "\n", re.M)
    if top_perms and WRITE.search(top_perms.group(1)):
        errors.append(f"{rel}: workflow-level permissions grant write; grant it per job")
    for job, body in jobs_of(text).items():
        if not BUILD_TOOL.search(body):
            continue
        if WRITE.search(body):
            errors.append(f"{rel}: job {job} runs a build tool and holds a write permission")
        if "secrets." in body:
            errors.append(f"{rel}: job {job} runs a build tool and reads a secret")
        if "github.token" in body or "GITHUB_TOKEN" in body:
            errors.append(f"{rel}: job {job} runs a build tool and puts the token in its environment")

# Every signing step must check its output before publishing, and missing secrets must fail
# when enforcement is on (including feed_only runs, which bypass the image publish job).
for workflow, step in [("release.yml", "Sign the plugin zip"), ("xteink.yml", "Sign the images"),
                       ("xteink.yml", "Sign the feed")]:
    workflow_text = (root / ".github/workflows" / workflow).read_text()
    block = workflow_text.split(f"      - name: {step}\n", 1)[1].split("\n      - ", 1)[0]
    if "feed-keys verify --tag" not in block or "jq -e '.enforce'" not in block:
        errors.append(f"{workflow}: {step} must verify signatures and require a key when enforced")
# Checksum verification covers metadata as well as binaries; updates require explicit review.
metadata = root / "android/companion/gradle/verification-metadata.xml"
ns = {"v": "https://schema.gradle.org/dependency-verification"}
verification = ET.parse(metadata).getroot()
if verification.findtext("v:configuration/v:verify-metadata", namespaces=ns) != "true":
    errors.append("Gradle dependency metadata verification must be enabled")
for artifact in verification.findall("v:components/v:component/v:artifact", ns):
    if not artifact.findall("v:sha256", ns):
        errors.append(f"Gradle artifact has no SHA-256: {artifact.get('name')}")

# Releases must reject a skipped reader job, and plugin changes must exercise it on PRs.
release_tests = (root / ".github/workflows/release-tests.yml").read_text()
reader_jobs = jobs_of(release_tests)
gate = reader_jobs.get("reader-required", "")
if not all(piece in gate for piece in ["needs: reader-startup", "always()", 'test "$READER_RESULT" = success']):
    errors.append("release-tests: required reader gate must reject skipped/failed startup flows")
if "grep -q ORBIT_REQUIRE_READER_FLOWS" not in reader_jobs.get("reader-startup", ""):
    errors.append("release-tests: old tags must not silently ignore the required-scenario flag")
# PR gates cover every base branch and path, including feature/*, companion-only
# changes, and the entire ordered overlay stack. Do not silently narrow the trigger.
pr_trigger = release_tests.split("  pull_request:\n", 1)[1].split("  workflow_call:", 1)[0]
if re.search(r"^\s+(?:branches(?:-ignore)?|paths(?:-ignore)?):", pr_trigger, re.M):
    errors.append("release-tests: every PR, including feature/*, must run all release stages without branch/path filters")
android_tests = reader_jobs.get("android", "")
if "run: ./gradlew --no-daemon testDebugUnitTest </dev/null" not in android_tests or "inputs.platform || 'all'" not in android_tests:
    errors.append("release-tests: PRs must run the full companion JVM suite, as releases do")
emulator = reader_jobs.get("android-emulator", "")
if not all(piece in emulator for piece in ("name: stage 3 android emulator", "arch: x86_64", "api-level: 30", "--tag release", "--serial emulator-5554", "assembleDebug", "persist-credentials: false")):
    errors.append("release-tests: real Android emulator stage must run every release scenario")
if not all(piece in emulator for piece in ("repository: ReactiveCircus/android-emulator-runner",
        "ref: 324029e2f414c084d8b15ba075288885e74aef9c", "patch_emulator.py",
        "uses: ./upstream/android-emulator-runner")):
    errors.append("release-tests: cached AVD boot requires the pinned runner's service-readiness shim")
if not ("actions/cache/restore@" in emulator and "actions/cache/save@" in emulator and
        emulator.index("name: Wait for snapshot shutdown") < emulator.index("name: Save clean boot snapshot") < emulator.index("name: All release-tagged")):
    errors.append("release-tests: cache only the clean AVD before installing test apps")
if "android-emulator" not in reader_jobs.get("android-receipt", "").split("runs-on:")[0]:
    errors.append("release-tests: passing Android receipts require the emulator stage")
simulator = reader_jobs.get("xteink", "")
if "run: orbify/xteink/scripts/apply.sh upstream" not in simulator or "inputs.platform || 'all'" not in simulator:
    errors.append("release-tests: simulator PR jobs must apply the complete overlay")
release_jobs = jobs_of((root / ".github/workflows/release.yml").read_text())
if not re.search(r"needs:\s*(?:tests\b|\[[^\]\n]*\btests\b)", release_jobs["build"]) or "platform: android" not in release_jobs["tests"]:
    errors.append("release: Android build must depend on the reusable reader gate")

# Cache reuse permits an intentional skip, never cancellation or a missing gate.
if "needs.plan.outputs.android_release_tests == 'false'" not in release_jobs["build"]:
    errors.append("release: skipped tests require matching source evidence")
xteink_jobs = jobs_of((root / ".github/workflows/xteink.yml").read_text())
# The release must use the same checked-in upstream as PR CI, even if a newer tag
# appears between runs. Execute the real lock step with a gh trap: no event may
# resolve a tag online or write a replacement lock commit.
lock_job = xteink_jobs["lock"]
if "contents: write" in lock_job or "sha: ${{ steps.l.outputs.sha }}" not in lock_job:
    errors.append("xteink: lock must be read-only and return the tested source commit")
lock_script = textwrap.dedent(lock_job.split("        run: |\n", 1)[1])
locked = next(line.split() for line in (root / "tools/upstreams.lock").read_text().splitlines()
              if line.startswith("crossink-v2.0 "))
with tempfile.TemporaryDirectory() as temp:
    temp = pathlib.Path(temp)
    trap = temp / "gh"
    trap.write_text("#!/bin/sh\nexit 91\n")
    trap.chmod(0o755)
    for event in ["pull_request", "push", "schedule", "workflow_dispatch"]:
        for requested in ["", locked[2], locked[3], "v2.99.0+untested"]:
            output = temp / "output"
            output.write_text("")
            env = dict(os.environ, PATH=str(temp) + os.pathsep + os.environ["PATH"],
                       GITHUB_EVENT_NAME=event, GITHUB_SHA="reviewed-source", INPUT_REF=requested,
                       GITHUB_OUTPUT=str(output))
            result = subprocess.run(["bash", "-c", lock_script], cwd=root, env=env,
                                    capture_output=True, text=True)
            rejected = requested == "v2.99.0+untested"
            if (result.returncode != (1 if rejected else 0) or
                    output.read_text() != ("" if rejected else "sha=reviewed-source\n")):
                errors.append(f"xteink: {event} must build only the reviewed lock (input {requested!r})")

# Execute the resolver's actual legacy-channel shell against a final upstream fixture.
# No network or publication: gh returns synthetic release bodies only.
resolve_step = xteink_jobs['resolve'].split('      - id: r\n', 1)[1].split('\n      - name:', 1)[0]
resolve_script = textwrap.dedent(resolve_step.split('        run: |\n', 1)[1])
with tempfile.TemporaryDirectory() as temp:
    temp = pathlib.Path(temp)
    fixture_tag = 'v2.0.0+bookorbit.1'
    fixture_lock = temp / 'upstreams.lock'
    fixture_lock.write_text('crossink-v2.0 ignored ' + fixture_tag + ' ' + 'a' * 40 + '\n')
    script = resolve_script.replace('tools/upstreams.lock', str(fixture_lock)).replace(
        '$(python3 tools/booksync-version.py unified)', 'false')
    trap = temp / 'gh'
    trap.write_text('#!/bin/sh\nprintf "upstream=' + fixture_tag + ' overlay-tree=' +
                    subprocess.check_output(['git', 'rev-parse', 'HEAD:xteink'], cwd=root, text=True).strip() + '\n"\n')
    trap.chmod(0o755)
    for event, promote, test_build, want in [
        ('workflow_dispatch', '', '', 'true'), ('push', '', '', 'true'),
        ('schedule', '', '', 'true'), ('push', 'true', '', 'true'),
        ('workflow_dispatch', 'true', '', 'false'),
        ('workflow_dispatch', 'true', 'true', 'false')]:
        output = temp / 'output'
        output.write_text('')
        env = dict(os.environ, PATH=str(temp) + os.pathsep + os.environ['PATH'],
                   GITHUB_EVENT_NAME=event, PROMOTE_STABLE=promote, TEST_BUILD=test_build,
                   FORCE='', GITHUB_RUN_NUMBER='900', RUN_BASE='100',
                   GITHUB_REPOSITORY='example/booksync', GITHUB_OUTPUT=str(output))
        result = subprocess.run(['bash', '-c', script], cwd=root, env=env,
                                capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
        outputs = dict(line.split('=', 1) for line in output.read_text().splitlines())
        assert outputs['prerelease'] == want, (event, promote, outputs)
        if event == 'push' or test_build:
            assert outputs['publish'] == 'false', outputs
        if event == 'workflow_dispatch' and promote and not test_build:
            assert outputs['publish'] == 'true', outputs
# Exercise both stable-publish guards with the real version CLI and a fixture manifest.
publish_step = xteink_jobs['publish'].split('      - name: Publish the release\n', 1)[1].split('\n      - name:', 1)[0]
publish_script = textwrap.dedent(publish_step.split('        run: |\n', 1)[1])
with tempfile.TemporaryDirectory() as temp:
    temp = pathlib.Path(temp)
    (temp / 'tools').mkdir()
    (temp / 'shared').mkdir()
    version_cli = temp / 'tools/booksync-version.py'
    version_cli.write_text((root / 'tools/booksync-version.py').read_text())
    fixture_lock = temp / 'upstreams.lock'
    fixture_lock.write_text('crossink-v2.0 ignored v2.0.0+bookorbit.1 ' + 'a' * 40 + '\n')
    called = temp / 'gh-called'
    trap = temp / 'gh'
    trap.write_text('#!/bin/sh\ntouch "$GH_CALLED"\n')
    trap.chmod(0o755)
    for version in ['0.11.4', '0.11.3-rc.17', '0.11.4-preview.1', '0.11.4-0.test.123',
                    '0.12.0', '0.12.0-rc.1']:
        (temp / 'shared/version.json').write_text(json.dumps({'version': version}))
        for stage in ['resolve', 'publish']:
            output = temp / 'output'
            output.write_text('')
            called.unlink(missing_ok=True)
            script = (resolve_script.replace('tools/upstreams.lock', str(fixture_lock))
                      .replace('tools/booksync-version.py', str(version_cli)) if stage == 'resolve'
                      else publish_script.replace('orbify/tools/booksync-version.py', str(version_cli)))
            env = dict(os.environ, PATH=str(temp) + os.pathsep + os.environ['PATH'],
                       GH_CALLED=str(called), GITHUB_EVENT_NAME='workflow_dispatch',
                       PROMOTE_STABLE='true', TEST_BUILD='false', FORCE='',
                       GITHUB_RUN_NUMBER='900', RUN_BASE='100', GITHUB_REF_NAME='v' + version,
                       GITHUB_REPOSITORY='example/booksync', GITHUB_OUTPUT=str(output),
                       PRERELEASE='false', TAG='xteink-v2.0.0.1000+bookorbit.1', SHA='a' * 40)
            result = subprocess.run(['bash', '-c', script], cwd=root, env=env,
                                    capture_output=True, text=True)
            stable = '-' not in version
            assert (result.returncode == 0) == stable, (stage, version, result.stdout, result.stderr)
            assert called.exists() == stable, (stage, version, 'rejected before any gh call')
            if not stable:
                assert output.read_text() == '', (stage, version, 'no publish outputs on rejection')

feed_job = xteink_jobs['feed']
assert "needs: [resolve, publish]" in feed_job
assert "--previous \"$RUNNER_TEMP/previous.json\"" in feed_job
assert "--promote-stable \"$PROMOTE_STABLE\"" in feed_job
assert "github.event_name == 'workflow_dispatch' && inputs.promote_stable && !inputs.test_build && !inputs.feed_only && needs.publish.result == 'success' && needs.resolve.outputs.prerelease == 'false'" in feed_job

if "needs.resolve.outputs.firmware_release_tests == 'false'" not in xteink_jobs["publish"]:
    errors.append("xteink: skipped emulated tests require matching source evidence")
for name, job in [("Android sign", release_jobs["sign"]), ("firmware dispatch", release_jobs["firmware"]),
                  ("Android feed", release_jobs["feed"]), ("firmware publish", xteink_jobs["publish"])]:
    if "!cancelled()" not in job:
        errors.append(name + ": cancellation must prevent publication")


# Reproduce dispatch publication with the plan artifact present. Apply the workflow's
# actual download selectors/paths, then execute its actual asset validation shell.
def check_firmware_publish_downloads():
    publish = xteink_jobs["publish"]
    version = "2.0.0.532-bookorbit.1-rc3"
    readers = {"x4-pro": "firmware-x4-pro", "x4-classic": "firmware-x4-classic",
               "default": "firmware-x3-x4"}
    artifacts = {"firmware-plan": {"release-plan.json": b'{}'},
                 "source-archive": {"source-test.tar.gz": b'source'}}
    for reader, firmware in readers.items():
        stem = f"{firmware}-v{version}"
        data = b"synthetic firmware"
        artifacts[f"firmware-{reader}-{version}"] = {
            stem + ".bin": data,
            stem + ".bin.sha256": f"{hashlib.sha256(data).hexdigest()}  {stem}.bin\n".encode(),
            stem + ".elf.gz": b"symbols", stem + ".parttable": b"partitions"}
    with tempfile.TemporaryDirectory() as temp:
        workspace = pathlib.Path(temp)
        for step in re.split(r"^      - ", publish, flags=re.M):
            if not step.startswith("uses: actions/download-artifact@"):
                continue
            fields = dict(re.findall(r"^          ([\w-]+): (.+)$", step, re.M))
            destination = workspace / fields.get("path", ".")
            selector = fields.get("pattern", fields.get("name"))
            selector = selector.replace("${{ needs.resolve.outputs.asset_version }}", version)
            for name, files in artifacts.items():
                if not fnmatch.fnmatchcase(name, selector):
                    continue
                target = destination
                if "pattern" in fields and fields.get("merge-multiple") != "true":
                    target /= name
                target.mkdir(parents=True, exist_ok=True)
                for name, data in files.items():
                    (target / name).write_bytes(data)
        plan = workspace / "plan/release-plan.json"
        assert plan.is_file(), "firmware plan must download separately for the notes steps"
        assert not (workspace / "firmware/release-plan.json").exists(), "plan leaked into firmware assets"
        for line in publish.splitlines():
            if "--plan " in line:
                assert "--plan plan/release-plan.json" in line, "plan consumer uses the wrong path"
        block = publish.split("      - name: Check the built files\n", 1)[1].split("\n      - ", 1)[0]
        script = textwrap.dedent(block.split("        run: |\n", 1)[1])
        environment = dict(os.environ, ASSET_VERSION=version,
                           MATRIX=json.dumps([{"firmware": fw} for fw in readers.values()]))
        def check():
            return subprocess.run(["bash", "-c", script], cwd=workspace / "firmware",
                                  env=environment, text=True, capture_output=True)
        result = check()
        assert result.returncode == 0, result.stdout + result.stderr
        # Keep the strict asset boundary: unrelated files still fail validation.
        (workspace / "firmware/unexpected.json").write_text("{}")
        result = check()
        assert result.returncode != 0 and "unexpected files:" in result.stdout, result.stdout + result.stderr


check_firmware_publish_downloads()

if errors:
    print("\n".join(errors), file=sys.stderr)
    sys.exit(1)
print(f"workflows: {len(files)} files pass the supply-chain rules")
