# Wildlife Intrusion Detection development workflow

Use https://github.com/jishnunnair/wildlife-intrusion-detection.git as the primary repository. Before editing, fetch origin and synchronize with main while preserving local work. Resolve conflicts carefully and ask for guidance if competing edits have ambiguous intent.

Keep the project organized and update README.md when project information, dependencies, installation or usage changes. Keep credentials, API keys, environment files, private media and temporary artifacts out of Git. Review the staged files and maintain .gitignore.

Run relevant tests and verification before committing. Commit completed, verified updates with descriptive messages and push to origin/main without waiting for a separate request. If the remote advances, fetch, integrate and verify again. Never force-push main. Report failed checks or blocked pushes accurately.

## Restoring context and interpreting requirements

Begin every task and new conversation by reading PROJECT_MEMORY.md, this file, SRS.md and README.md. Use the working directory as the project knowledge base. Before answering, recommending or editing, inspect relevant dependencies in requirements.txt, technical decisions in docs/, implementation in src/, dashboard/ and database/, and inputs and test resources in data/ and evaluation/. Inspect additional files as needed. Continue from existing work across sessions.

SRS.md governs requirements, objectives, constraints and scope. Identify discrepancies between the SRS, other documentation and implementation. Explain scope departures before implementation and obtain explicit permission for changes to approved requirements. Base answers on project evidence, cite locations where useful, distinguish planned and working features, and ask for missing information only after checking the files.

## Maintaining the project

Reuse existing code and dependencies. Keep changes modular, readable and maintainable, preserve working behavior, test implementations and fixes, and obtain permission before deleting important files. Keep the work suitable for university submission, demonstrations, viva examinations and portfolio use.

Maintain root PROJECT_MEMORY.md after meaningful progress or approved decisions. Record objectives, scope, status, architecture and approval state, completed and pending work, limitations, prior solutions, tests actually run, future plans and user preferences. Keep it concise and distinguish confirmed facts from proposals. Synchronize affected documentation with the implementation.

For development tasks, check Git status before fetching, safely synchronize, read the relevant files, implement, verify, update documentation and memory, review and stage relevant changes, commit, push and verify the remote commit. Use main by default unless a different branch is requested. Preserve unrelated work and avoid destructive Git operations without explicit permission. Give the exact reason for synchronization failures. Answer read-only questions without creating a commit.
