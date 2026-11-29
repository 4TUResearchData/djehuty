# Contributing Guidelines

Thanks for your interest in contributing! 🎉  
We welcome all contributions - code, documentation, bug reports, or ideas.

When contributing, remember to follow our [Code of Conduct](https://github.com/4TUResearchData/djehuty/blob/main/CODE_OF_CONDUCT.md).

## How to Contribute?

- **Report bugs or request features** by opening an issue.
    - By opening an issue you can be in touch with us to request a new feature or report a bug. Check in the Report bugs or request features section how to make the request.
    - Before proposing a larger feature, check the [roadmap](https://github.com/4TUResearchData/djehuty/blob/main/docs/roadmap.md) to see whether it is already planned or being explored.
- **Code contributions:** pick an open issue or propose a new idea.
    - Do you have development skills? You can also contribute by helping us to develop djehuty. Check the Code contributions section on how to become a developer contributor.

## Recognition of Contributions

All contributions - whether it’s code, bug reports, or ideas are appreciated and recognized. Contributors may be credited in release notes or project acknowledgments. Thank you for helping make the project better!

Contributors are listed in [contributors.md](./docs/contributors.md), following the [All Contributors](https://allcontributors.org/) specification. Every kind of contribution counts, not only code.

### How to be added

Comment on an issue or pull request with `@all-contributors please add @username for <types>`, or ask a maintainer. If your contribution happened outside GitHub, or you don't have an account, write
to [info@djehuty.4tu.nl](mailto:info@djehuty.4tu.nl) and a maintainer will add you.

We currently use these types: `code`, `doc`, `ideas`, `bug`, `security`, `question`, `review`, `design` and `talk`. See the
[emoji key](https://allcontributors.org/en/reference/emoji-key/) for what each one means. If none of these seem to fit, feel free to suggest another type.

### How to be removed

If you would rather not be listed, or want an entry or a type removed, write to [info@djehuty.4tu.nl](mailto:info@djehuty.4tu.nl) and a maintainer will remove
it.

## License

Contributions are accepted under djehuty's [license](https://github.com/4TUResearchData/djehuty?tab=License-1-ov-file), the GNU Affero General Public License, version 3 or later.

## Join the community

Contributors are encouraged to take part in the
[djehuty community](https://djehuty.4tu.nl/community/), where users and
contributors connect, share ideas and discuss recent developments and upcoming work. Join the monthly
[Community Hours](https://djehuty.4tu.nl/community/community-hour/); the community website has the meeting information. The
[roadmap](https://github.com/4TUResearchData/djehuty/blob/main/docs/roadmap.md) shows where the project is heading. 

Questions and ideas are welcome in
[Discussions](https://github.com/4TUResearchData/djehuty/discussions), where you can start a conversation any time. Bugs and concrete feature requests
belong in [issues](https://github.com/4TUResearchData/djehuty/issues).

## Contribution workflows

### Report bugs or request features

We welcome contributions in the form of bug reports and feature suggestions. Here’s how to make them most useful:

1. **Look for Existing Issues**

    Before opening a new report or suggestion, [check the issue tracker](https://github.com/4TUResearchData/djehuty/issues) to see if it’s already been raised. This helps prevent duplicates and keeps the conversation focused.

2. **Submit a New Issue**

    If you don’t find an existing issue, create a new one using the appropriate template. Add relevant labels if applicable.

3. **Provide Useful Information**

    - **For Bugs:** Explain the steps to reproduce the problem, what you expected to happen, what actually happened, and include any relevant screenshots, logs, or environment details. If an AI tool helped you find the problem, see [Use of AI tools](#use-of-ai-tools).
    - **For Feature Suggestions:** Describe the idea clearly and explain why it would improve the project.

4. **Participate in Discussion**

    Be ready to answer questions or provide additional details. Open discussion helps the team understand the issue and work toward the best solution.

### Code contributions

1. **Check or open an issue**

    Before you start work, **search the [issue tracker](https://github.com/4TUResearchData/djehuty/issues)** to see if your idea is already being discussed.

    - If you find a relevant issue, comment to say you’re taking it on and, if possible, assign yourself. If you cannot assign, leave a comment like *Working on this* so maintainers know.
    - If no issue exists, open a new issue using the issue template and include: a short, descriptive title; a brief explanation of the problem or feature and why it’s needed.
      - ⚠️ **IMPORTANT**: **Do not discuss security-related aspects**: to report a vulnerability, please see [SECURITY.md](https://github.com/4TUResearchData/djehuty/blob/main/SECURITY.md)

2. **Work from a fork**

    Contributors should work from a fork of the repository. Maintainers may work directly on the main djehuty instance. If you’re new to the fork-and-pull-request workflow, [check out the First Contributions](https://github.com/firstcontributions/first-contributions) guide for a step-by-step introduction.

3. **Clone and create a branch**

    Clone your fork to your local machine and create a new branch for your work.

4. **Set up your development environment**

    Follow the [Development environment](#development-environment) instructions below to install the prerequisites, start a local instance, and run the tests. Make sure you can build and test the project locally before starting your contribution.

5. **Work on your branch and open a PR**

    - Make your changes on your branch.
    - Commits must be verified, see the [commit signature verification guide](https://docs.github.com/en/authentication/managing-commit-signature-verification/about-commit-signature-verification) for more details.
    - Once your work is ready for review, open a Pull Request (PR) against the main project repository.
      - Provide a clear description of what you changed and link the related issue.
      - Use the PR template - you will see it once you open a PR,  and check the approval checklist before submitting.
      - If you used AI tools, see [Use of AI tools](#use-of-ai-tools).
      - ⚠️ **IMPORTANT**: **Do not open a PR for a security issue**: to report a vulnerability, please see [SECURITY.md](https://github.com/4TUResearchData/djehuty/blob/main/SECURITY.md)

6. **Final approval and merge**

    After review and approval, your PR must be squashed into a single commit. Once the checklist is complete, a maintainer will rebase-merge it into the main branch to keep the history clean.

## Use of AI tools

AI-assisted contributions are welcome and are reviewed on the same merits as any other contribution. This applies to code and any other content you submit.

**You are responsible for what you submit.** Treat AI output as a suggestion, not a finished contribution. Review it, test it and make sure
you understand it before submitting. You remain the author whatever tools
you used, so AI tools do not need to be credited as co-authors.

**Be able to explain your changes.** Reviewers want to talk to people. You should be able to explain why a change works and how it fits the project, and to respond to review comments yourself. 

**Respect licences.** Make sure what you submit is compatible with djehuty's [licence](#license), including any material the tool may have reproduced from other sources.

**Disclosure is encouraged, not required.** If an AI tool contributed significantly, a short note in the pull request description helps reviewers understand the context. The pull request template has an optional field for this.

**Help with writing is welcome.** Using AI to phrase, translate or polish descriptions, comments and reports is fine, especially if English is not your first language. Check that the text says what you mean, and take part in the discussion yourself rather than passing reviewer feedback to a tool and posting the result.

**Bug and security reports.** If an AI tool helped you find a problem, verify it yourself before reporting it (for example by reproducing it), and say what you could not verify. Please write the report yourself rather than pasting unchecked generated text.

**Quality matters.** Unchecked, low-quality generated contributions put an unfair burden on reviewers and may be closed,  as may changes the author cannot explain.

**Reviewing.** Maintainers may use AI tools to assist a review, but a person makes the final decision on whether a contribution is accepted.

This guidance may change as tools and the legal situation evolve, and will be reviewed periodically.

---

## Development environment

### Prerequisites

- [Git](https://git-scm.com/downloads)
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- [Docker](https://docs.docker.com/get-docker/) (with Compose)
- [just](https://github.com/casey/just#installation)

Optional:

- [Quarto](https://quarto.org/docs/get-started/), only to build the community
  site locally with `just docs-community`. Everything else, including the
  Markdown documentation (`just docs-md`) and the API reference
  (`just openapi`), works without it, and the published site is built in CI.

### Getting started

```bash
git clone https://github.com/4TUResearchData/djehuty.git
cd djehuty/
```

To install your working copy into the current Python environment:

```bash
pip install .
```

### Running the development environment

To spin up a fully working local instance, run:

```bash
just dev
```

This builds and starts Docker containers for djehuty and
[Virtuoso](https://github.com/openlink/virtuoso-opensource) (SPARQL store).
On first run, the database is automatically initialized with categories,
licences, and a dev account with full admin privileges — no extra setup needed.

Once running:

- **djehuty**: http://localhost:8080 (auto-login, no auth setup needed)
- **Virtuoso SPARQL**: http://localhost:8890/sparql (useful for troubleshooting)

Edit any Python file under `src/` and the server reloads automatically.

To start the development environment with a Virtuoso database backup
(e.g. to test against specific production data):

```bash
just db_backup=path/to/prod-2025-10-09_#1.bp dev
```

Point `db_backup` at any one of the backup files. All siblings sharing
the same prefix in that directory are applied in order, so a full backup
plus its incrementals (e.g. `prod-2025-10-09_#1.bp`, `…_#2.bp`,
`…_#3.bp`) are restored together.

To stop and remove the development environment, run `just clean`.
To see all available commands, run `just --list`.

### Running the tests

The project includes an end-to-end test suite built with
[Playwright](https://playwright.dev/python/) and
[pytest](https://docs.pytest.org/). Tests run against a live djehuty +
Virtuoso stack seeded with test data — all in containers, so no host
Python or browser setup is required.

```bash
just test
```

That single command builds the test image (with Playwright and
chromium), brings up Virtuoso and djehuty, loads the SPARQL
permissions, runs `--initialize`, applies the seed dataset, and runs
the suite inside the docker network. Coverage data lands in
`docker/coverage/`; failure screenshots in `docker/test-results/`.

Filter the run with any pytest argument:

```bash
just test -m smoke              # one marker
just test -k test_homepage      # by keyword
just test tests/test_auth.py    # specific file
```

#### Marker isolation

CI runs each marker (`smoke`, `auth`, `dataset`, `admin`, `embargo`,
`citation`, `versioning`, …) in its own job with a fresh stack, so a
test never sees data left over from another marker. `just test` runs
everything against one shared stack, which is faster but means a few
state-sensitive tests can fail locally that pass in CI. When that
happens, run the affected marker on its own:

```bash
just clean   # drop volumes for a truly fresh stack
just test -m citation
```

#### CI

Tests run automatically on every push via GitHub Actions. Each runner
in the matrix invokes `just test -m <marker>` against the same compose
stack used locally, so a green `just test` on your laptop reproduces
what CI sees. Screenshots are captured on failure and uploaded as
artifacts; coverage from each shard is combined into a single report.

### Linting

Code style is enforced with [Ruff](https://docs.astral.sh/ruff/) on every
Python file except `src/djehuty/web/wsgi.py`. New files
are checked automatically. Ruff also formats the Python code blocks in
Markdown files; put `<!-- fmt: off -->` and `<!-- fmt: on -->` around a block
to leave it as it is.

```bash
just lint
```

This runs `ruff check` (bugs, style errors, import sorting) and
`ruff format --check` on those files, using the Ruff version pinned
in `uv.lock`. CI runs the same recipe on every push and pull request, so a
clean `just lint` locally means a green Lint job.

```bash
just format
```

That applies Ruff's automatic formatting and fixes to the same paths.

### Building the documentation

The documentation site is built with MkDocs. See
[Documentation](https://github.com/4TUResearchData/djehuty/blob/main/README.md#documentation)
in the README for how to build and preview it locally.

---

## Commits

Pull requests are squashed before merging.
Keep changes focused, avoid unrelated modifications, and use clear commit messages. 
When possible follow the [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) convention:

- `feat: add search filters`
- `fix: prevent duplicate uploads`
- `docs: improve contributing guide`

---

## Releases

Releases are handled by maintainers and automated by GitHub Actions. See [RELEASE.md](https://github.com/4TUResearchData/djehuty/blob/main/RELEASE.md) for the step-by-step procedure.

---

💡 By contributing to this project, you help us build a positive and supportive [community](https://djehuty.4tu.nl/community/). Thank you!
