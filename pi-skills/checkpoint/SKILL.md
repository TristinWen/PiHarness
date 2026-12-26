---
name: checkpoint
description: Record a temporary Git checkpoint, review a task diff or undo an explicitly selected tracked file.
disable-model-invocation: true
---

# Review and restore tracked changes

Use Git from the selected repository root in PowerShell. For a review, start with `git status --short` and the user's requested scope. Pi's `/file-diff` shows tool edits. Shell changes also need Git inspection.

## Snapshot on request

To mark a boundary before a change or capture the verified result, run this block once per boundary.

```powershell
$point = git stash create
if ($LASTEXITCODE -ne 0) { throw 'Cannot record working tree' }
if (-not $point) { $point = git rev-parse --verify HEAD }
if ($LASTEXITCODE -ne 0 -or -not $point) { throw 'No usable commit' }
$point
```

Record each full ID in the conversation as before or after. This leaves the worktree, index and stash list intact. Snapshots cover tracked files only, may include unrelated tracked changes and can expire during Git maintenance. Do not push them. Never reconstruct a missing before ID from HEAD.

## Preview and selective undo

Use `git diff --stat $before $after` and `git --literal-pathspecs diff $before $after -- $file` to review. Use the two recorded IDs and a single quoted repository-relative file path. Check that the diff contains only the requested changes. Stop if the IDs are missing, the file was added, removed, renamed or staged during the task, or unrelated edits overlap.

Only on an explicit request to undo the selected file, set those three variables in one PowerShell call and run the following. Keep untracked files and the index untouched.

```powershell
if ($file -isnot [string] -or -not (Test-Path -LiteralPath $file -PathType Leaf)) { throw 'Expected one existing file' }
git --literal-pathspecs ls-files --error-unmatch -- $file
if ($LASTEXITCODE -ne 0) { throw 'Expected a tracked file' }
git --literal-pathspecs diff --cached --quiet -- $file
if ($LASTEXITCODE -ne 0) { throw 'Review staged changes manually' }
foreach ($point in @($before, $after)) {
    if ($point -notmatch '^(?:[a-f0-9]{40}|[a-f0-9]{64})$') { throw 'Missing checkpoint' }
    git cat-file -e "${point}:$file"
    if ($LASTEXITCODE -ne 0) { throw 'Path absent from checkpoint' }
}
git --literal-pathspecs diff --quiet $after -- $file
if ($LASTEXITCODE -ne 0) { throw 'File has changed since review' }
git --literal-pathspecs restore --worktree --source=$before -- $file
if ($LASTEXITCODE -ne 0) { throw 'Restore failed' }
git --literal-pathspecs diff --exit-code $before -- $file
if ($LASTEXITCODE -ne 0) { throw 'Restore did not match the checkpoint' }
```

Report the restored file and any remaining changes. Never reset the branch or discard other files.
