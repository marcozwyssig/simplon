"""`ci: take_over: true` (si#1436): a push to the default branch takes over a green run of ci.yml for the same content.

SAME CONTENT IS THE TREE ID, never a message, a time or a branch name. Only runs started by a push or by hand count: there
the commit GitHub names is the one that ran. A `pull_request` run checks out the merge of the branch and its base, and
GitHub's API names no commit for that, so such a run says nothing here.

WHAT READS MORE THAN THE CONTENT IS NOT TAKEN OVER: two commits of one content differ in their history. Measured on this
repository: a merge whose tree a pull request had tested went red in `test:release-notes`, which reads the merges since the
last tag. Those commands run in a job of their own (`HISTORY_JOB`).

WHENEVER ANYTHING IS UNCLEAR THE RUN DOES ITS OWN WORK. The script writes its output as its last act, every way out before
that says why, and the job's own red does not turn the run red.
"""
from __future__ import annotations

from collections.abc import Mapping

#: The job that decides, the step in it whose outputs name the run taken over, and the kernel step it is made of.
JOB = "takeover"
STEP = "takeover"
#: The job of the commands that read more than the content, where a run was taken over.
HISTORY_JOB = "history"
#: What a job does where a run was taken over (`workflowschema.Job.on_takeover`).
SKIPPED, ONLY = "skipped", "only"

NAME = "Look for a green run of the same content"
#: The waits of the script and of the copied report together are shorter, so that a slow GitHub ends in "do the work". GitHub's
#: workflow syntax (read 2026-12-28) says that a job over its time is cancelled, and that `continue-on-error` lets a run pass
#: when a job fails. Whether that holds for a cancelled job it does not say, so nothing here leans on it.
TIMEOUT_MINUTES = 5

NOTE = (
    "si#1436: `ci: take_over: true`. A push to the default branch asks GitHub for a green run of this file for the same "
    "content (the commit's tree id), started by a push or by hand at most 24 hours ago, in which every job below ran and "
    "ended green. The newest run of that content decides: a red or unfinished one is not passed over. Where there is one, the jobs below are skipped, and the summary of this run names it with its link: "
    "that is how a run that took over is told from one that ran. A skipped job is not green here, so a run that took over "
    "is never taken over itself.",
    "Whenever anything is unclear (no such run, GitHub does not answer, a forced push, this run started again by hand) the "
    "jobs below run, and the log of this job says why. It checks nothing out, only reads, and cannot turn the run red.",
    "A pull request's runs do not count: they test the merge with the base, and GitHub does not say which commit that was. "
    "So there is something to take over where branches are pushed under `ci: trigger: push`, or somebody started this file "
    "by hand on the branch.",
    "A job that is skipped writes no cache either: what this file keeps in the Actions cache is not renewed by a push that "
    "took over, and GitHub removes a cache nobody read for 7 days.")
HISTORY_NOTE = (
    "si#1436: the commands that read more than the content of the commit (its history, the tags, the date), so another "
    "run's verdict is not theirs. Where a run was taken over they run here and can turn this run red; otherwise they run "
    "in their place above and this job is skipped.")

#: Bash with `gh` and `jq`, both on GitHub's hosted Linux machines. It reads its `env:` alone. Every call
#: ends after half a minute, and all of them with the copy of the report fit into `TIMEOUT_MINUTES`.
#: A matrix cell is asked by its name: GitHub calls it `<job> (<value>)`, or `<job> (<value>, <value>)` with all of its row.
SCRIPT = r"""at="$(mktemp -d)"
nothing() {
  echo "$1"
  echo "Nothing taken over, the jobs of this run do the work: $1" >> "$GITHUB_STEP_SUMMARY"
  exit 0
}
ask() { timeout -k 5 25 gh api "$1" > "$2"; }
[ "$GITHUB_RUN_ATTEMPT" = 1 ] || nothing "this run was started again by hand"
[ "$FORCED" = false ] || nothing "the push was forced"
ask "repos/$GITHUB_REPOSITORY/git/commits/$GITHUB_SHA" "$at/commit" || nothing "GitHub did not answer which content this commit has"
tree="$(jq -er '.tree.sha | strings' "$at/commit")" || nothing "GitHub named no content for this commit"
for event in push workflow_dispatch; do
  ask "repos/$GITHUB_REPOSITORY/actions/workflows/ci.yml/runs?event=$event&per_page=100" "$at/runs" || nothing "GitHub did not answer which $event runs there are"
  jq -r --arg event "$event" --arg tree "$tree" --arg own "$GITHUB_REPOSITORY" --argjson this "$GITHUB_RUN_ID" '
    .workflow_runs[] | select(.event == $event and .id != $this
      and ((.path // "") | split("@")[0]) == ".github/workflows/ci.yml" and .head_repository.full_name == $own
      and .head_commit.tree_id == $tree)
    | [(.run_started_at | fromdateiso8601), if .status == "completed" then "ended \(.conclusion)" else "has not ended" end,
       .id, .run_attempt, .head_sha, .html_url] | @tsv' "$at/runs" >> "$at/found" || nothing "the list of the $event runs could not be read"
done
[ -s "$at/found" ] || nothing "there is no run of this content among the latest 100 of a push and the latest 100 started by hand"
unfinished="$(awk -F '\t' '$2 == "has not ended" { print $6; exit }' "$at/found")"
[ -z "$unfinished" ] || nothing "a run of the same content has not ended yet: $unfinished"
sort -rn "$at/found" | head -n 1 > "$at/newest"
IFS=$'\t' read -r _ ended run attempt sha url < "$at/newest"
[ "$ended" = "ended success" ] || nothing "the newest run of the same content $ended: $url"
ask "repos/$GITHUB_REPOSITORY/git/commits/$sha" "$at/theirs" || nothing "GitHub did not answer which content the commit of $url has"
[ "$(jq -r '.tree.sha' "$at/theirs")" = "$tree" ] || nothing "the commit of $url has other content"
ask "repos/$GITHUB_REPOSITORY/actions/runs/$run/attempts/$attempt/jobs?per_page=100" "$at/jobs" || nothing "GitHub did not answer which jobs $url had"
why="$(jq -r --argjson planned "$PLANNED" '
  .jobs as $jobs | if .total_count > 100 then "it has more than 100 jobs, and they are not all listed" else
    [$planned[] | . as $one | (if $one.cells == [] then [$one.job] else [$one.cells[] | "\($one.job) (\(.)"] end)[] as $name
      | [$jobs[] | select(.name == $name or (.name | startswith($name + ")") or startswith($name + ",")))] as $ran
      | if ($ran | length) != 1 then "job \u0027\($name)\(if $one.cells == [] then "" else ")" end)\u0027 is missing, or listed twice"
        else $ran[0] | if .status != "completed" or .conclusion != "success" then "job \u0027\(.name)\u0027 ended \(.conclusion)"
          elif (.started_at | fromdateiso8601) < now - 86400 then "job \u0027\(.name)\u0027 started more than 24 hours ago"
          else empty end end] | first // "" end' "$at/jobs")" || nothing "the jobs of $url could not be read"
[ -z "$why" ] || nothing "$url does not count: $why"
echo "Taken over: $url"
echo "**Taken over, not run again:** the checks and tests of [run $run]($url), which ended green for the same content (tree \`$tree\`)." >> "$GITHUB_STEP_SUMMARY"
printf 'run=%s\nurl=%s\n' "$run" "$url" >> "$GITHUB_OUTPUT"
"""

LOST_NAME = "Say that the test report was not copied"
LOST_SCRIPT = r"""echo "::warning title=The test report was not copied::It is with the run that was taken over: $URL"
echo "The test report could not be copied; it is with [the run that was taken over]($URL)." >> "$GITHUB_STEP_SUMMARY"
"""


def behind(extras: Mapping[str, object], on: str) -> dict[str, object]:
    """A job's `extras` where it waits for the deciding job. `!cancelled()` replaces GitHub's own `success()`, because the
    deciding job is skipped on every other event and may be red; so each other job this one needs is asked for its success
    here, except where the job has a condition of its own that says what it waits for (the report, the cleanup)."""
    declared = extras.get("needs") or ()
    needs = [declared] if isinstance(declared, str) else [str(each) for each in declared]  # type: ignore[attr-defined]
    needs = [need for need in needs if need != JOB]  # the cleanup needs every job, this one too
    own = str(extras.get("if") or "").removeprefix("${{").removesuffix("}}").strip()
    said = ["!cancelled()", f"needs.{JOB}.outputs.run {'==' if on == SKIPPED else '!='} ''"]
    if "cancelled()" not in own:
        said += [f"needs.{need}.result == 'success'" for need in needs]
    if own and own != "!cancelled()":
        said.append(f"({own})")
    return {"needs": [JOB, *needs] if needs else JOB, "if": f"${{{{ {' && '.join(said)} }}}}",
            **{key: value for key, value in extras.items() if key not in ("needs", "if")}}
