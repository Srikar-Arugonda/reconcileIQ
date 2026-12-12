# Repository Guidelines

## Project Structure

The root `README.md` is the repository's only tracked file at the initial commit. ReconcileIQ has yet to establish locations for application code, tests, or assets. When introducing a component, document its purpose and directory in the README so contributors can find the implementation and its tests.

## Build, Test, and Development

Run commands from the repository root unless a component documents a different working directory. For documentation changes, run `git diff --check` to catch whitespace errors in unstaged tracked changes. Use `git diff --cached --check` for staged changes, including new files. The repository has yet to define build, lint, test, or local startup commands. If a change introduces tooling, document the prerequisites and exact commands in the README.

## General rules
- Always read files in /specs before implementing
- Code should be simple and readable
- Avoid overengineering

## Required Workflow
1. Read the specs in the /specs directory
2. Generate tasks.md if it does not exist
3. Implement based on the tasks
4. Create automated tests
5. Ensure all acceptance criteria pass


## Coding Style and Testing

Use Markdown headings and backticks for commands, paths, and identifiers in documentation. For new code, follow the chosen language's formatting conventions and keep names descriptive. Once a formatter or linter is configured, use it for files in its scope. When adding executable code, cover the behavior introduced by the change and document how to run the tests. Establish file naming and coverage conventions when the test framework is introduced.

## Commits and Pull Requests

The history starts with `Initial Commit`. Use short, descriptive commit subjects. In pull requests, describe what changed and why, list the checks you ran, and link the relevant issue when one exists. Include screenshots when the change affects a visible interface.
