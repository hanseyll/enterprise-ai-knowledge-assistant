# Engineering Code Review Guidelines

## Requirements

Every pull request needs at least two approvals before it can be merged, and one of the approvers must be a code owner of the affected area. Continuous integration must pass, including unit tests, linting and the dependency vulnerability scan.

## Size

Pull requests should change fewer than 400 lines. Larger changes must be split, or reviewed in a synchronous walkthrough with the reviewers.

## Turnaround

Reviewers respond to review requests within one business day. Authors address comments or explain why they disagree; disagreements that cannot be settled are escalated to the tech lead.

## Security-Sensitive Changes

Changes to authentication, authorization, cryptography or payment code require an additional review from the application security team.

## Merging

Squash merging is the default. Commit messages follow the Conventional Commits format. Feature flags are used for incomplete features instead of long-lived branches.
