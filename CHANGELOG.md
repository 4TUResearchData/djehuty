# Changelog

All notable changes to djehuty are documented in this file. Newest releases
appear first; this file is the source of truth for release notes.

Commit links point to <https://github.com/4TUResearchData/djehuty>.

## [v26.10]

This release consists of 14 commits made by 4 authors.

The main change is that deposits now keep their folder structure. The release
also shows all keywords in the edit forms and collapses long keyword lists on
the landing page, sends the ORCID iD when adding an author in the collection
editor, removes an outdated install step from the contributing guide, adds new
contributors to the contributor list, and updates dependencies.

### New features

- Keep the folder structure of a deposit: a whole folder can be uploaded from the edit page, the dataset page shows the files in their folders, and "download all files" keeps the folders in the ZIP. ([39d2bc5](https://github.com/4TUResearchData/djehuty/commit/39d2bc56))

### Documentation

- Remove the outdated `pip install .` step from the contributing guide. ([260f5da](https://github.com/4TUResearchData/djehuty/commit/260f5da0))
- Add new contributors to the contributor list. ([82dda86](https://github.com/4TUResearchData/djehuty/commit/82dda86b), [6723bff](https://github.com/4TUResearchData/djehuty/commit/6723bffc), [0fb29e1](https://github.com/4TUResearchData/djehuty/commit/0fb29e10))

### Bugfixes

- Show all keywords in the dataset and collection edit forms instead of the first ten, and collapse long keyword lists on the landing page behind a "+N more" toggle. ([50253c2](https://github.com/4TUResearchData/djehuty/commit/50253c21))
- Send the ORCID iD when adding a new author in the collection editor. ([8eda8c0](https://github.com/4TUResearchData/djehuty/commit/8eda8c0a))

### Incremental improvements

- Update the Python dependencies. ([49668c4](https://github.com/4TUResearchData/djehuty/commit/49668c41), [838b072](https://github.com/4TUResearchData/djehuty/commit/838b0724), [aba7ae4](https://github.com/4TUResearchData/djehuty/commit/aba7ae44), [f88fa81](https://github.com/4TUResearchData/djehuty/commit/f88fa81f), [20bf8b3](https://github.com/4TUResearchData/djehuty/commit/20bf8b3a))
- Update GitHub Actions. ([59fd826](https://github.com/4TUResearchData/djehuty/commit/59fd826c))
- Update the Python base image used for the Docker image. ([212ae6d](https://github.com/4TUResearchData/djehuty/commit/212ae6d7))


## [v26.9.2]

This release consists of 23 commits made by 4 authors.

It requires a resource title whenever a resource DOI is given, shows the draft's
references and keywords in the edit form of a new version, points the version
links in the DataCite metadata the right way, stops physical samples from
listing the same creator twice, makes IIIF work in the container image, takes
version numbers from a single versioning service,
removes the legacy Figshare backup feature and a shadowed configuration module,
lints all Python files with Ruff by default, adds the public roadmap to the
documentation, gives more recognition to contributors, and updates the Python
dependencies and GitHub Actions.

### Documentation

- Add the public roadmap to the documentation. ([09df935](https://github.com/4TUResearchData/djehuty/commit/09df9350))
- Give more recognition to contributors and link to the discussions. ([36aa237](https://github.com/4TUResearchData/djehuty/commit/36aa2373))
- Add new contributors to the contributor list. ([bed70ce](https://github.com/4TUResearchData/djehuty/commit/bed70cef), [0e066be](https://github.com/4TUResearchData/djehuty/commit/0e066be6), [93750e0](https://github.com/4TUResearchData/djehuty/commit/93750e0b))
- Update the community hour website. ([75146b2](https://github.com/4TUResearchData/djehuty/commit/75146b2d))

### Bugfixes

- Require a resource title when a resource DOI is given, on submit and publish. ([92f7431](https://github.com/4TUResearchData/djehuty/commit/92f7431e))
- Show the draft's references and keywords in the edit form of a new version, instead of the published version's. ([f57852c](https://github.com/4TUResearchData/djehuty/commit/f57852cd))
- Point the version links in the DataCite metadata the right way: a version is a version of the dataset's main DOI and a new version of the one before it. ([6180f5b](https://github.com/4TUResearchData/djehuty/commit/6180f5b5))
- Don't list the same creator twice on a physical sample, and reuse matching author records when adding creators. ([4523b73](https://github.com/4TUResearchData/djehuty/commit/4523b736))
- Bundle pyvips and libvips in the container image so IIIF works. ([53cfff3](https://github.com/4TUResearchData/djehuty/commit/53cfff3f))

### Incremental improvements

- Update the Python dependencies. ([9a40d71](https://github.com/4TUResearchData/djehuty/commit/9a40d718), [47ade66](https://github.com/4TUResearchData/djehuty/commit/47ade669), [15294a7](https://github.com/4TUResearchData/djehuty/commit/15294a7e), [4640c70](https://github.com/4TUResearchData/djehuty/commit/4640c705), [d491ec2](https://github.com/4TUResearchData/djehuty/commit/d491ec24))
- Update the GitHub Actions. ([b2022c4](https://github.com/4TUResearchData/djehuty/commit/b2022c41))

### Technical debt

- Take version numbers from a single versioning service. ([dacc0a4](https://github.com/4TUResearchData/djehuty/commit/dacc0a48))
- Remove the legacy Figshare backup feature. ([a0fe078](https://github.com/4TUResearchData/djehuty/commit/a0fe0784))
- Remove the shadowed `src/djehuty/web/config.py`. ([510fe2c](https://github.com/4TUResearchData/djehuty/commit/510fe2c0))
- Lint and format the schema module and the community calendar script with Ruff, and lint all Python files by default. ([a2d5262](https://github.com/4TUResearchData/djehuty/commit/a2d5262f), [5757cc3](https://github.com/4TUResearchData/djehuty/commit/5757cc34), [16b0c54](https://github.com/4TUResearchData/djehuty/commit/16b0c549))


## [v26.9.1]

This release consists of 12 commits made by 5 authors.

It updates the DataCite record when an administrator changes a licence, lists all
references in the edit forms, adds an AI use policy and AGENTS.md for contributors, 
lints and formats the database module with Ruff and enforces it, 
puts community issues on the project board, and updates the community calendar.

### Documentation

- Add an AI use policy and AGENTS.md. ([a32801b](https://github.com/4TUResearchData/djehuty/commit/a32801b4))
- Update the community calendar with the agenda for the next community hours. ([1a60488](https://github.com/4TUResearchData/djehuty/commit/1a60488d))

### Bugfixes

- Update the DataCite record when an administrator changes a licence. ([e963e27](https://github.com/4TUResearchData/djehuty/commit/e963e27a))
- Show all references in the dataset and collection edit forms in a scrollable list. ([b42cdda](https://github.com/4TUResearchData/djehuty/commit/b42cdda8))
- Fix the download-all message and the token name error by using `show_message()` (issue #440). ([5efffee](https://github.com/4TUResearchData/djehuty/commit/5efffeeb))

### Incremental improvements

- Update the Python dependencies. ([79c000e](https://github.com/4TUResearchData/djehuty/commit/79c000e8), [9606a2e](https://github.com/4TUResearchData/djehuty/commit/9606a2e0), [9db88e8](https://github.com/4TUResearchData/djehuty/commit/9db88e8e)), [5cc6945](https://github.com/4TUResearchData/djehuty/commit/5cc6945b587f89a3d38c9017cde052b9a7deab38)
- Update the GitHub Actions. ([751141d](https://github.com/4TUResearchData/djehuty/commit/751141d9), [1925657](https://github.com/4TUResearchData/djehuty/commit/1925657f))
- Add a workflow that puts community issues on the project board. ([d8e5f39](https://github.com/4TUResearchData/djehuty/commit/d8e5f397))

### Technical debt

- Lint and format the database module with Ruff, and enforce it. ([e558628](https://github.com/4TUResearchData/djehuty/commit/e5586281))


## [v26.9]

This release consists of 18 commits made by 4 authors.

It introduces soft deletion of datasets, fixes large-file uploads and several UI
issues around publisher names and missing DOIs, retires the deprecated autotools,
Guix and RPM build tooling in favour of just/uv, refreshes the Python dependencies
and GitHub Actions, extends Ruff enforcement to the web UI module, and improves
the documentation and community website.

### New features

- Soft delete a dataset. ([6841a87](https://github.com/4TUResearchData/djehuty/commit/6841a878))

### Documentation

- Fix the link to the newsletter subscription. ([e5c08e9](https://github.com/4TUResearchData/djehuty/commit/e5c08e96))
- Remove stale parts of the contributing workflow. ([7a141c8](https://github.com/4TUResearchData/djehuty/commit/7a141c8f))
- Add the new djehuty logo to the documentation. ([b2a0579](https://github.com/4TUResearchData/djehuty/commit/b2a05795))
- Update the community website with the notes from the last community hour. ([da92fd9](https://github.com/4TUResearchData/djehuty/commit/da92fd91))

### Bugfixes

- Restore the plain-text publisher name with an icon-only ROR link. ([7d3c886](https://github.com/4TUResearchData/djehuty/commit/7d3c886b))
- Fix an error while uploading large files. ([56736f7](https://github.com/4TUResearchData/djehuty/commit/56736f77))
- Show the DOI when an associated publication has no title. ([df34471](https://github.com/4TUResearchData/djehuty/commit/df34471e))

### Incremental improvements

- Update the Python dependencies. ([c922e44](https://github.com/4TUResearchData/djehuty/commit/c922e445), [c8ffa3b](https://github.com/4TUResearchData/djehuty/commit/c8ffa3bb), [3efd25d](https://github.com/4TUResearchData/djehuty/commit/3efd25de), [8b9d51d](https://github.com/4TUResearchData/djehuty/commit/8b9d51dd), [e3233b0](https://github.com/4TUResearchData/djehuty/commit/e3233b0c), [1857370](https://github.com/4TUResearchData/djehuty/commit/18573704))
- Update the GitHub Actions. ([9e29998](https://github.com/4TUResearchData/djehuty/commit/9e299980), [a44ac32](https://github.com/4TUResearchData/djehuty/commit/a44ac32a))

### Technical debt

- Remove the deprecated autotools, Guix and RPM build tooling. ([c1be342](https://github.com/4TUResearchData/djehuty/commit/c1be3426))
- Lint and format the web UI module with Ruff, and add it to the enforced scope. ([dbb60d8](https://github.com/4TUResearchData/djehuty/commit/dbb60d80))


## [v26.8.2]

This patch release consists of 14 commits made by 5 authors.

It resolves a security advisory on collaborative article-metadata authorization,
aligns the v3 article search API with the legacy behaviour, fixes several UI
issues around Preview expiry dates, notifications and the mobile viewport, writes
a collection's dataset list only once, refreshes dependencies, extends Ruff
enforcement to the web validator, stabilises the end-to-end tests, and documents
the djehuty Community.

### Security

See the published advisories for details, impact and remediation.

- Missing authorization on collaborative article metadata operations across 13 `/v2/account/articles` routes. ([GHSA-3gh2-4q87-wcjx](https://github.com/4TUResearchData/djehuty/security/advisories/GHSA-3gh2-4q87-wcjx))

### Documentation

- Add information about the djehuty Community to the README and CONTRIBUTING. ([95bd036](https://github.com/4TUResearchData/djehuty/commit/95bd03666106d527e9ca3ea1f539e2b81b36a613))

### Bugfixes

- Match the v3 article search API to the legacy behaviour for partial queries. ([d745e2f](https://github.com/4TUResearchData/djehuty/commit/d745e2f29ba3708ec161bd1683c61aa6805a375c))
- Roll over month and year ends when a Preview sets an expiry date. ([10db53f](https://github.com/4TUResearchData/djehuty/commit/10db53fb19c530553db7e3958ec0cad18161c8ed))
- Stack notifications and keep the previous colour. ([0a87f26](https://github.com/4TUResearchData/djehuty/commit/0a87f26c2057f85949503179f374989434cb5385))
- Write a collection's dataset list only once. ([af3d6af](https://github.com/4TUResearchData/djehuty/commit/af3d6af220703d00696ef3a136d99a86bb30ab08))
- Pin the viewport and banner, and make the help icons touchable. ([fc8b3f0](https://github.com/4TUResearchData/djehuty/commit/fc8b3f08e2aee462596320a242f2684953ff8e05))

### Incremental improvements

- Improve the djehuty logs so they can be rotated with logrotate.d. ([8c15359](https://github.com/4TUResearchData/djehuty/commit/8c1535966b76507bdec0148b4abd2e782fdf2a72))
- Update the Python dependencies. ([f275d77](https://github.com/4TUResearchData/djehuty/commit/f275d77a223ac52033db66aed16d5c21d53dc9fc), [2050a59](https://github.com/4TUResearchData/djehuty/commit/2050a59840318e7af06ca4d9d0b33708a4acee0b), [d4b3746](https://github.com/4TUResearchData/djehuty/commit/d4b374675e42dce9b14ab9513f304038a498252b))

### Technical debt

- Lint and format the web validator with Ruff, and add it to the enforced scope. ([780a469](https://github.com/4TUResearchData/djehuty/commit/780a469ab7ec78288a18b62c07029b5129304d1f))
- Fix four flaky or failing end-to-end tests. ([ea83b16](https://github.com/4TUResearchData/djehuty/commit/ea83b16437fb15d464c23590af551264634ec7d3))


## [v26.8.1]

This patch release consists of 12 commits made by 3 authors.

It corrects the homepage subject-tile links, keeps apostrophes readable in text,
refines the storage-maintenance mode, speeds up dataset search, relabels the
dataset deposit type, and refreshes dependencies.


### Bugfixes

- Rename the metadata deposit type label from 'File deposit' to 'Dataset deposit'. ([9c4907e](https://github.com/4TUResearchData/djehuty/commit/9c4907ea6ed4ed297b0e55012daa307910800405))
- Point the homepage subject tiles at the right category. ([cead808](https://github.com/4TUResearchData/djehuty/commit/cead80871090441073c8bff3acc247caf1b1e379))
- Keep apostrophes literal in text instead of showing their HTML entity. ([526cffb](https://github.com/4TUResearchData/djehuty/commit/526cffb6df92728308e96bce2e3b37c2e98ee502))
- Skip the filesystem checks while storage-maintenance mode is active. ([a9c578c](https://github.com/4TUResearchData/djehuty/commit/a9c578c84e94506fa66332c417186b154953a28c))

### Incremental improvements

- Show the expected end date in the storage-maintenance banner. ([96b624a](https://github.com/4TUResearchData/djehuty/commit/96b624a6d7fe786f762c9bd43c2d4d80940c19bd))
- Only join the tags list when a dataset search filter needs it, avoiding unnecessary work on every dataset query. ([723f5f3](https://github.com/4TUResearchData/djehuty/commit/723f5f39764b5d82441fffa2209b6836e2f3aafb))
- Update the Python dependencies. ([1ff0fcf](https://github.com/4TUResearchData/djehuty/commit/1ff0fcffd0e12ebdf477f1a61c20ae345e032f3e), [4a4a759](https://github.com/4TUResearchData/djehuty/commit/4a4a7593a7de3a4c5e86b34df33564d82cb4ac4e))
### Technical debt

- Serve the /review/ pages from the new HTTP stack. ([cc1b491](https://github.com/4TUResearchData/djehuty/commit/cc1b4911ca5e5f913566d0d340683f8462360082))
- Lint and format the web formatter with Ruff, and add it to the enforced scope. ([74683fc](https://github.com/4TUResearchData/djehuty/commit/74683fc876ef1bb1e5edf729e39efade024c847a))


## [v26.8]

This release consists of 7 commits made by 3 authors.

It adds an optional shared Valkey cache backend and an optional
storage-maintenance mode, adds a COLLECT button to the physical samples page,
lets depositors clear the 'Derived From' metadata field again, and extends Ruff
enforcement to the XML formatter.

### New features

- Add a COLLECT button to the physical samples page. ([554eefc](https://github.com/4TUResearchData/djehuty/commit/554eefccc13792dd4b1fa2be9fcb22676d643187))
- Add an optional shared Valkey cache backend, so several instances can share one cache instead of each keeping its own on disk. ([5ef3478](https://github.com/4TUResearchData/djehuty/commit/5ef3478f6599166b98d8320b284a216cf64afc13))
- Add an optional storage-maintenance mode, which answers file requests with `503` while browsing and editing metadata stay available. ([71739c0](https://github.com/4TUResearchData/djehuty/commit/71739c0aaae4495e9c641ff24880f39813377927))

### Bugfixes

- Allow the 'Derived From' metadata field to be cleared. ([435521b](https://github.com/4TUResearchData/djehuty/commit/435521bc47e9f3bf2594fbfa26cff72855e5a104))
- Avoid an error when publishing a dataset that has a Git repository. ([TBD](https://github.com/4TUResearchData/djehuty/commit/TBD))

### Incremental improvements

- Update python dependencies. ([82a5071](https://github.com/4TUResearchData/djehuty/commit/82a50714bb6cbdb53c7f3021482851f775cb4694), [2f4555f](https://github.com/4TUResearchData/djehuty/commit/2f4555f82aac7fe2c9957b6d3999a4f2049d1600))

### Technical debt

- Lint and format the XML formatter with Ruff, and add it to the enforced scope. ([5b75957](https://github.com/4TUResearchData/djehuty/commit/5b75957acb457e31c6f9fef5acb0d12b97b97338))

## [v26.7.2]

This patch release makes maintenance mode work without any external resource,
and refreshes the Docker base image.

### Bugfixes

- Serve maintenance mode without reaching the database or storage, so the maintenance page is shown even while the back-ends are offline. ([e91d106](https://github.com/4TUResearchData/djehuty/commit/e91d106c))

### Incremental improvements

- Update the Python base image used for the Docker image. ([06f7400](https://github.com/4TUResearchData/djehuty/commit/06f74006))

## [v26.7.1]

This patch release resolves five coordinated-disclosure security advisories in
the shared djehuty codebase, alongside documentation, a bugfix and dependency
updates.

### Security

See the published advisories for details, impact and remediation.

- Privilege escalation to administrator via unverified e-mail change in `PUT /v3/profile`. ([GHSA-jj2h-4p8q-v53g](https://github.com/4TUResearchData/djehuty/security/advisories/GHSA-jj2h-4p8q-v53g))
- Session-token disclosure via file `upload_token` enabling account takeover. ([GHSA-j7qm-mfj9-7hvh](https://github.com/4TUResearchData/djehuty/security/advisories/GHSA-j7qm-mfj9-7hvh))
- Missing authorization on collaborative file operations (list/read/add/delete). ([GHSA-p9rx-3rr4-xm8r](https://github.com/4TUResearchData/djehuty/security/advisories/GHSA-p9rx-3rr4-xm8r))
- Account e-mail enumeration via `/v3/accounts/search`. ([GHSA-mc23-9g93-mxmh](https://github.com/4TUResearchData/djehuty/security/advisories/GHSA-mc23-9g93-mxmh))
- Restricted file disclosure through version-ambiguous download authorization. ([GHSA-p325-q859-8h8w](https://github.com/4TUResearchData/djehuty/security/advisories/GHSA-p325-q859-8h8w))

> After upgrading, operators should **invalidate all existing sessions**
> (`/admin/maintenance/clear-sessions`), because the `upload_token` issue exposed
> live session tokens. A server restart alone does not revoke them.

### Documentation

- Add IGSN API documentation. ([2902512](https://github.com/4TUResearchData/djehuty/commit/2902512a))

### Bugfixes

- Add missing `edit_author` functions in `edit-collection.js`. ([1dad77f](https://github.com/4TUResearchData/djehuty/commit/1dad77fd))

### Incremental improvements

- Update Python dependencies. ([bd95236](https://github.com/4TUResearchData/djehuty/commit/bd95236e), [a014db9](https://github.com/4TUResearchData/djehuty/commit/a014db9a), [99beb6a](https://github.com/4TUResearchData/djehuty/commit/99beb6a7))

## [v26.7]

This release consists of 5 commits made by 2 authors.

It lets administrators remove files from a version of a published dataset, and
includes IGSN and documentation improvements.

### New features

- Allow administrators to remove files from a version of a published dataset. ([3420599](https://github.com/4TUResearchData/djehuty/commit/34205999fa37dbfa21f5f5057611b9ad78c9462c))

### Bugfixes

- Allow e-mail subdomains to use IGSN. ([50ec548](https://github.com/4TUResearchData/djehuty/commit/50ec548b2e09f6fdba6d5a7f7a81b6006758333d))
- Point the API documentation link to the repository's own OpenAPI docs. ([7fb0805](https://github.com/4TUResearchData/djehuty/commit/7fb0805cc84d178c610534ceb10f6abb9e85d0d8))

### Documentation

- Add a reference to the template used to create the community website. ([209ceb3](https://github.com/4TUResearchData/djehuty/commit/209ceb3fad862bffb45a2f6e5b419898eb275113))
- Add a clause about commercial solicitation to the Code of Conduct. ([4411b77](https://github.com/4TUResearchData/djehuty/commit/4411b772a8e6deda3ede72f63470446e89416c11))

## [v26.6]

This release consists of 29 commits made by 7 authors.

We're happy to announce that this release includes IGSN support for physical samples and a new HTTP stack built upon
`fastapi`, along with other incremental improvements and better documentation.

### New features

- Add a new HTTP implementation, starting with the foundation. ([9d2424d](https://github.com/4TUResearchData/djehuty/commit/9d2424db6bcff0dae74db2ed72fe1736f8b856b3))
- Add the v2 API to the new HTTP implementation. ([f04c472](https://github.com/4TUResearchData/djehuty/commit/f04c472f002e54534f5a5daf644f5bbd8cb520c1))
- Add the v3 API to the new HTTP implementation. ([16469f8](https://github.com/4TUResearchData/djehuty/commit/16469f848abe71abd13a9492eb734b4468ce3fc3))
- Introduce physical objects with metadata editing. ([cb241eb](https://github.com/4TUResearchData/djehuty/commit/cb241eb0c7fb008f5c5e492619079288c6f619cb))
- Add IGSN support for physical samples. ([6bdee58](https://github.com/4TUResearchData/djehuty/commit/6bdee58ed0e9150bc8475839b20b4ccfb52f7324))

### Documentation

- Publish the community site together with the documentation. ([97b3341](https://github.com/4TUResearchData/djehuty/commit/97b3341b8cda019e52a21e414115b4a056301edb))
- Align the documentation styling with the community site. ([df0321a](https://github.com/4TUResearchData/djehuty/commit/df0321ad4481a80b142acd83c545ee37b624533d))
- Remove the duplicate Community navigation entry. ([d013044](https://github.com/4TUResearchData/djehuty/commit/d0130447fec759eac0424a8c354dca0b6e3a2960))
- Remove a superfluous section from the community hour page. ([2614214](https://github.com/4TUResearchData/djehuty/commit/26142144f8073c1fde493306eb4407442d98ef31))
- Add API documentation pages. ([aaa6cb4](https://github.com/4TUResearchData/djehuty/commit/aaa6cb4d015189fde9194548c8f4c09cc08a8fed))
- Add a deployment guide and restructure the README file. ([8c560ee](https://github.com/4TUResearchData/djehuty/commit/8c560ee6d6b66b428da0054b023bdf5971197ba6))
- Improve CONTRIBUTING.md. ([1fea1c8](https://github.com/4TUResearchData/djehuty/commit/1fea1c8078b9de1d7f7a084defeaf81613744a86))
- Update RELEASE.md. ([a7803ef](https://github.com/4TUResearchData/djehuty/commit/a7803ef00493e57ac84b747dd863d584503ff7ee))

### Incremental improvements

- Reuse active authors matching an email address or ORCID. ([4485d8a](https://github.com/4TUResearchData/djehuty/commit/4485d8aac981867a839fbb7e752afabafc559ffe))
- Replace the Figshare API notice with a link to the new API reference. ([50f960c](https://github.com/4TUResearchData/djehuty/commit/50f960c96810b15e73a9dfac404a54abc666a4ed))

### Technical debt

- Lint and format the web cache and I/O helpers with Ruff, and enforce it. ([78ff956](https://github.com/4TUResearchData/djehuty/commit/78ff95667689fad02a5fa0fb6583b98d45eceda3))
- Test downloads from S3. ([bc93bf5](https://github.com/4TUResearchData/djehuty/commit/bc93bf5322295847acdc9a641f3b6568ec31b1e0))

## [v26.5]

This release consists of 17 commits made by 3 authors.

This release includes new features, bugfixes, documentation updates, and
incremental improvements.

### New features

- Add custom-style support to Djehuty. ([0823985](https://github.com/4TUResearchData/djehuty/commit/0823985b089e3f98abb78e40de29547629673b32))

### Documentation

- Add documentation sections explaining custom-style loading. ([86d503b](https://github.com/4TUResearchData/djehuty/commit/86d503b1f48b50d7d2877740c1ec6128835378b5))

### Bugfixes

- Fix duplicate "collect" UI on dataset pages, and improve the UI flow. ([e05528c](https://github.com/4TUResearchData/djehuty/commit/e05528c2c552a8abf8d1165bca569dcf82a06ae5))
- Use a consistent cite-button label. ([d4a768e](https://github.com/4TUResearchData/djehuty/commit/d4a768e74b795f64da005f32b165094b17765d4c))

### Incremental improvements

- Add a minimum keyword count to the metadata form. ([a294fbf](https://github.com/4TUResearchData/djehuty/commit/a294fbffef94a495cbe6180b10cb79c4a4db9e42))

## [v26.4.1]

This patch release consists of 9 commits made by 3 authors.

This patch release includes bugfixes, minor updates in documentation and improvements.

### Documentation

- Update documentation with new email addresses for information and security reporting. ([61228d4](https://github.com/4TUResearchData/djehuty/commit/61228d4ef7a331eeac4ed7f085823ffc2651756b))

### Bugfixes

- Remove netid username from author's name. ([2d5428c](https://github.com/4TUResearchData/djehuty/commit/2d5428c8e4b64a6e96f74b56f9d19f4fab57c80a))
- Allow correct collection when selected using COLLECT button. ([e7dd5c9](https://github.com/4TUResearchData/djehuty/commit/e7dd5c97797c6a97e82890f1b995c225c7abaf69a))
- Remove ROR link from institution name (only link on icon remains). ([0dda062](https://github.com/4TUResearchData/djehuty/commit/0dda062868aee40b53faa0923a161a17a2655e05))

### Incremental Improvements

- Improved downloads of large files allowing to resume started downloads in case of failure. ([9a6af80](https://github.com/4TUResearchData/djehuty/commit/9a6af80b372b23a7df605894261fe3cf92f5f668))
- Update Python, GitHub Actions and Docker dependencies for security and performance. ([ad56ce4](https://github.com/4TUResearchData/djehuty/commit/ad56ce423d9de5afbb3a53787e7bb87600e2a73b), [329335b](https://github.com/4TUResearchData/djehuty/commit/329335b25291b79189189b18b4d1ec4644912caa), [0418d2e](https://github.com/4TUResearchData/djehuty/commit/0418d2e375c3662f9bc7e7f31547a098ffa7cdd9))

## [v26.4]

The fourth release of 2026 consists of 12 commits made by 3 authors.

This release gives administrators two new tools for correcting the record after
publication.

### New features

- Add an administrative dashboard action to retract a published dataset. ([a358518](https://github.com/4TUResearchData/djehuty/commit/a35851850e24c72fa48c76711125977c86b9f7a4))
- Add an administrative action to merge user accounts and transfer their ownership. ([83cbe0d](https://github.com/4TUResearchData/djehuty/commit/83cbe0d3799ae74ec6331d7143b92ecb66cd643d))
- Show the djehuty version in the page footer. ([ed9f9c8](https://github.com/4TUResearchData/djehuty/commit/ed9f9c89719abea0d96931b1d050fc2c32b5ef7e))

### Incremental improvements

- Set up Ruff linting and formatting. ([45805c2](https://github.com/4TUResearchData/djehuty/commit/45805c2e50501b98d92cbb39966b00040d548c69))
- Update Python, GitHub Actions and Docker dependencies for security and performance. ([7c5ca35](https://github.com/4TUResearchData/djehuty/commit/7c5ca352da3fe83e2ba09a0e1f6136f997d364f8),
[02a4ad1](https://github.com/4TUResearchData/djehuty/commit/02a4ad1f7d4e0c2be556056c497680fa24b4854e),
[dc35b9a](https://github.com/4TUResearchData/djehuty/commit/dc35b9a7006489076fce710e65921dd4452b3e1f),
[36d0698](https://github.com/4TUResearchData/djehuty/commit/36d0698aa56e14d017fc74a28b14973eee643ee2),
[ac3967f](https://github.com/4TUResearchData/djehuty/commit/ac3967ff7f7511121fbb7c26d991f52fc717820d))

### Documentation

- Migrate the documentation to Markdown and publish it with MkDocs. ([3f28684](https://github.com/4TUResearchData/djehuty/commit/3f28684da8fb51fed2b69b418de2bd84d756b48a))
- Remove the documentation section from README.md now that it lives in the docs site. ([dd8f54b](https://github.com/4TUResearchData/djehuty/commit/dd8f54bf95b0836a2f5b4611b32bccc52601ae22))
- Add a documentation issue template. ([5a2e2b5](https://github.com/4TUResearchData/djehuty/commit/5a2e2b5aed0babd005c903e10b1df706a6cb9078))


## [v26.3.3]

This patch release fixes the Djehuty container image, which failed to start
because the published wheel shipped none of the bundled resources. Both the
container image and the Python wheel are now complete.

### Bugfixes

- Fix the djehuty container image and improves the python whells. ([e53aa4a](https://github.com/4TUResearchData/djehuty/commit/e53aa4a6f0ef4468ed0f65109f1198c0bd0802ca))

## [v26.3.2]

This patch release includes 5 commits focused on security, maintenance and dependencies.

### Incremental improvements

- Create a support for database migrations. ([dee251c](https://github.com/4TUResearchData/djehuty/commit/dee251c20c9e9e27fbbb76e526fecddbc9758646))
- Update Python dependencies for security and performance. ([70fbb8b](https://github.com/4TUResearchData/djehuty/commit/70fbb8be809571c62626bb65a716a720b2e84386),
[11ce5e8](https://github.com/4TUResearchData/djehuty/commit/11ce5e8cf1e49b97bbfb8f8baf93fe93ff29deca))

### Bugfixes

- Restrict search order to an allow-list. ([897c915](https://github.com/4TUResearchData/djehuty/commit/897c9159334ccbde530ba19bbcfaad09a21d3f53))
- Escape the session name field before templating. ([f9f3e47](https://github.com/4TUResearchData/djehuty/commit/f9f3e470d0fcf74ff6bf1a67c0451078f14d2862))

## [v26.3.1]

This patch release includes 12 commits focused on maintenance and bug fixes.
It updates multiple Python, Docker, and GitHub Actions dependencies, improves
the image build process, deprecates Python 3.9 support, and fixes an issue that
could generate duplicate groups in the database.

### Incremental improvements

- Deprecate Python 3.9 support. ([6b25918](https://github.com/4TUResearchData/djehuty/commit/6b25918bb9112bd3f69c5bec3f74ad8c0399decd))
- Make the production Docker image build the same way as the development image.
([b651c96](https://github.com/4TUResearchData/djehuty/commit/b651c969d1226cad6e6d1c8d2c878dae3a69b048))
- Update the Docker base image to the latest patched python version.([60ce009](https://github.com/4TUResearchData/djehuty/commit/60ce009cb8468b53c6922e91a789aabca9ac8221))
- Update GitHub Actions dependencies.([4995863](https://github.com/4TUResearchData/djehuty/commit/4995863f654cafc5d9c282b36b21272e80248eac),
[0aef7c8](https://github.com/4TUResearchData/djehuty/commit/0aef7c8bab2154d56c71bcf35b890290087f7436))
- Update Python dependencies for security and performance. ([bc89ceb](https://github.com/4TUResearchData/djehuty/commit/bc89cebc71c0db10a27c253122b52cf9b618c097),
[64a0ef5](https://github.com/4TUResearchData/djehuty/commit/64a0ef52a1777cb8cd174318810e9e7364cdeda0),
[ee4ef99](https://github.com/4TUResearchData/djehuty/commit/ee4ef99c4fc5989f827e937268871a44e911e3be),
[b30a44c](https://github.com/4TUResearchData/djehuty/commit/b30a44c6dd22941e480fb32ee69aa88414c0dbbe))

### Bugfixes

- Fix an issue where `start` could generate duplicate groups in the database. ([2ffafde](https://github.com/4TUResearchData/djehuty/commit/2ffafde812ec8653275c530437aa05c597e00e5a))

## [v26.3]

The third release of 2026 consists of 21 commits made by 3 authors.

We’ve kicked off a new phase of improvements focused on reliability, usability, 
and long-term sustainability. This release expand automated testing and automated 
process and quality assurance efforts, helping make Djehuty more robust, efficient, 
and easier to evolve for both users and developers.

### New features

- Add JSON as a supported Djehuty config format alongside XML to support future cloud-native deployments. ([6ace7fe](https://github.com/4TUResearchData/djehuty/commit/6ace7fe252325c517682fd4e0f7bf88d5e6ed21b))
- Add dashboard for administrative changes in published datasets allowing embargo dates updates. ([e14c93d](https://github.com/4TUResearchData/djehuty/commit/e14c93d8b42562fe6d5a6e7e81d0a05af1f6b8d1))
- Add dashboard for administrative changes in published datasets allowing licenses updates. ([34a9909](https://github.com/4TUResearchData/djehuty/commit/34a9909e6c4d7d71e17555a7ec4b24628e52d0e7))
- Add ROR link to the landing page of the publications. ([68aa989](https://github.com/4TUResearchData/djehuty/commit/68aa9891108523ba806b2e6c2f7f7475d67bd233))

### Incremental improvements

- Add E2E testing setup using Playwright. ([0f587a2](https://github.com/4TUResearchData/djehuty/commit/0f587a2da459b1db210d9c6c33d4ee00eb6a2df3)
- Add code coverage using codecov. ([d50761a](https://github.com/4TUResearchData/djehuty/commit/d50761adbf6d3293bc387c5888bb68aaa659ec2a))
- Add container image and python build workflow for automate release and test process. ([75cad1e](https://github.com/4TUResearchData/djehuty/commit/75cad1e8b194c8c45c207a3768c94e737f2c55e8))
- Add process to do easy restore of the database for the development environment. ([c66cb30](https://github.com/4TUResearchData/djehuty/commit/c66cb30ae99ee7120da7bfd8bb3f9f36c092519d))
- Add configuration to support sub-submenus in the layout. ([d54d2d5](https://github.com/4TUResearchData/djehuty/commit/d54d2d56f98cf41ab8b3b7fc89dfab5c4d19a2bd))
- Add image support for non-font awesome icons. ([7e8e0b0](https://github.com/4TUResearchData/djehuty/commit/7e8e0b078d600c13b90697f7e452988b06ae45ba))
- Update python dependencies for security and performance. ([2ec35fd](https://github.com/4TUResearchData/djehuty/commit/2ec35fd17c3ac525c8f48eef370d994a785e2e09))

### Bugfixes

- Implement S3 factory for reusable clients to lower memory footprint. ([4dbc4ca](https://github.com/4TUResearchData/djehuty/commit/4dbc4cac1f9cc90bdc8546f41d2065fb98b046e1))

### Documentation

- Documents the full release process and add a CHANGELOG.md file as single source of historical changes. ([58f075e](https://github.com/4TUResearchData/djehuty/commit/58f075e03329a3e769e9d1b1fdf9b31a2039600e))

## [v26.2]

The second release of 2026 consists of 9 commits made by 2 authors.

### Documentation

- Add SECURITY.md with coordinated disclosure policy. ([9076560](https://github.com/4TUResearchData/djehuty/commit/9076560f16f1b18c20120d5093d60b271f357f18))
- Update GOVERNANCE.md Diagram as a code. ([f1108ed](https://github.com/4TUResearchData/djehuty/commit/f1108ed8dce7b03c6ea57347c3e962605afab3c7))

### Bugfixes

- Fix documentation build issues and make debugging it easier. ([d0f3f95](https://github.com/4TUResearchData/djehuty/commit/d0f3f957561fc51fa2e2854d404bbceaecef42a3))
- Fix new author fields not displaying in collections. ([60ec8bf](https://github.com/4TUResearchData/djehuty/commit/60ec8bf4c35e03e1f4cf0c59f0c491fe68cd9691))

### Incremental improvements

- Add option to disable “Full content embargo”. ([42b6eb1](https://github.com/4TUResearchData/djehuty/commit/42b6eb1a9991da9288bfc12571d91606b004d1f9))
- Add custom message to dataset file deposit. ([5f42855](https://github.com/4TUResearchData/djehuty/commit/5f42855a88cf86dbb21c5c111504fda95a2e3f69))
- Make primary menu layout dynamic and flexible. ([0f3f8d9](https://github.com/4TUResearchData/djehuty/commit/0f3f8d9b95dc2e0ae96fc5b5088af8dd6a8c5c52))
- Implement easy development start process with djehuty. ([c8635b4](https://github.com/4TUResearchData/djehuty/commit/c8635b4c7bc9ca53cbb4efe0d16e3e8e763a7652))
- Create dependabot.yml file to monitors dependencies. ([fdbeee7](https://github.com/4TUResearchData/djehuty/commit/fdbeee753a57d31664a4fb8f7a1bd830bdc5084c))

## [v26.1]

The first release of 2026 consists of 10 commits made by 4 authors.

### New features

- Introduce CODECHECK request in metadata form. ([c61eed8](https://github.com/4TUResearchData/djehuty/commit/c61eed80e18ff9f89d4030ca91ad5a314e799c6f), [f6143dd](https://github.com/4TUResearchData/djehuty/commit/f6143dd18514bf8012ff967087cf0e656726de2e))

### Documentation

- Add contributing guidelines, code of conduct, and governance document. ([4e66a99](https://github.com/4TUResearchData/djehuty/commit/4e66a99611189d2832a4c9754075986aace1bb39), [afd028d](https://github.com/4TUResearchData/djehuty/commit/afd028d081c1192ecfe7f03a610ae9005aeb7785), [7b10467](https://github.com/4TUResearchData/djehuty/commit/7b10467a462975ccc0145658e3d6269f41aa2fdb))
- Update contact information and copyright license. ([4c5de37](https://github.com/4TUResearchData/djehuty/commit/4c5de37067420fa11851351ea20060cfbb100a15), [53bf4e0](https://github.com/4TUResearchData/djehuty/commit/53bf4e0b4ec5c45746ea63f6922285d4e30b21f0))
- Add issue and pull request templates. ([568f94d](https://github.com/4TUResearchData/djehuty/commit/568f94d3c1a212304e520a93a5935f7eba43b340))

### Bugfixes

- Fix rendering of DOI in private viewing. ([d93ff4b](https://github.com/4TUResearchData/djehuty/commit/d93ff4b3195f129e2dff2d7641c8cb7f71e19602))

### Incremental improvements

- Add support for symbolic links in generated zip files. ([2bc0e4e](https://github.com/4TUResearchData/djehuty/commit/2bc0e4e27bff8f0dee00634aeb33f9328b7da0cf))

## [v25.6]

The June release of 2025 consists of 15 commits made by 3 authors.

### New features

- Add initial support to display a CodeWorks badge. ([4b3d521](https://github.com/4TUResearchData/djehuty/commit/4b3d5212b5bd0d26cd6e928b9bf9c9e23a4e4439))
- Add auto-completion support for keywords. ([0324453](https://github.com/4TUResearchData/djehuty/commit/032445341f6a066ba15cd37579dfd866ed4948a4))

### Bugfixes

- Return empty list upon error in `/v3/datasets/<uuid>.git/contributors`. ([5a7c70c](https://github.com/4TUResearchData/djehuty/commit/5a7c70c0662f4cd2c7b3fc2a67a771e311c6512d))
- Avoid duplicating entries in the funding autocompletion. ([a538873](https://github.com/4TUResearchData/djehuty/commit/a53887390a9bee48a2ba3bf9d76f050e4e285c49))

### Incremental improvements

- Improve documentation. ([3458987](https://github.com/4TUResearchData/djehuty/commit/3458987dbb65b284334d6303615a4ef5c1c546db), [9edb43e](https://github.com/4TUResearchData/djehuty/commit/9edb43e9c09024c1195ae5cd2a4deedc837daf3e), [f15e95f](https://github.com/4TUResearchData/djehuty/commit/f15e95f9dad16a3369db42e90f04c65edb946771))
- Improve the caching system. ([4b1c054](https://github.com/4TUResearchData/djehuty/commit/4b1c054f7dd7dd564f4de12d1bd114852b1e288b), [4cee56a](https://github.com/4TUResearchData/djehuty/commit/4cee56a6fd01226f4982c5b9378180fc7a8fd5ca))
- Introduce permission to recalculate statistics. ([5c6beab](https://github.com/4TUResearchData/djehuty/commit/5c6beab7792da231c53c180c8b0be33eebdc5620))
- Improve contrast of the "connect with ORCID" button. ([c1b4d1b](https://github.com/4TUResearchData/djehuty/commit/c1b4d1bfcc3d1074d2137119b53c7766f2fe3d2f))

## [v25.5]

The May release of 2025 consists of 14 commits made by 3 authors. This release contains a security fix for a SPARQL injection found by Thomas Thelen and a a security fix for a HTML injection found by Anass Ksiber. Many thanks to both for reporting and assisting in resolving these vulnerabilities.

### UI revisions

- Introduce an "Interoperability" section with links to the RO-Crate metadata API and the IIIF manifest. ([2a49687](https://github.com/4TUResearchData/djehuty/commit/2a49687d0fab911f52b461f806dd7eadcc15df30))

### Security

- Properly escape session cookie value. ([da1cbf2](https://github.com/4TUResearchData/djehuty/commit/da1cbf2b15155ce4541ab7ca81f3102067fb749f))
- Avoid possibility of HTML injection in the search page. ([4f479f6](https://github.com/4TUResearchData/djehuty/commit/4f479f6869a2b7eeaf7cd78832419014eddf06f8))

### Bugfixes

- Avoid re-creating the Handle configuration. ([80f1f2e](https://github.com/4TUResearchData/djehuty/commit/80f1f2e3e06b2b85cede6b17e75793bb0ab2d670))
- Ensure the v2 API respects the depositing-domains property. ([45941d2](https://github.com/4TUResearchData/djehuty/commit/45941d2d9217ff2c389a0072002249dac64c5645))
- Don't show file metadata for restricted datasets in RO-Crate output. ([b81c730](https://github.com/4TUResearchData/djehuty/commit/b81c730ec7d36e88f3cb4461c2920c5ec2d79f6c))
- Improve render quality of PDF files in the IIIF Image API. ([6556bf2](https://github.com/4TUResearchData/djehuty/commit/6556bf2ff6d7dd57ea8630199e7738dfbd49686f), [ffb3596](https://github.com/4TUResearchData/djehuty/commit/ffb35961a7bc24477913ca428c44001543342e8a))
- Document acceptable parameters for various API endpoints. ([b5dea01](https://github.com/4TUResearchData/djehuty/commit/b5dea019bcaaa1e3beae643ab8ed4c8776e0e532))
- Distribute missing files in the release tarball. ([76b2951](https://github.com/4TUResearchData/djehuty/commit/76b29514e469a28ad3bfc080a2711672aa0f3765))

### Technical debt

- Simplify the `dist-docker` target. ([7b08aae](https://github.com/4TUResearchData/djehuty/commit/7b08aae0f3c44447869d7dab53bbb65678ce3747))

## [v25.4]

The April release of 2025 consists of 51 commits made by 4 authors.

### New features

- Implement IIIF Presentation API. ([1eb35f4](https://github.com/4TUResearchData/djehuty/commit/1eb35f4f424e379462a34a9f032a14d74892d052), [b052e5d](https://github.com/4TUResearchData/djehuty/commit/b052e5dc7a0a469a5f49d3d6d035fe45f37b4dc5), [9dca2ff](https://github.com/4TUResearchData/djehuty/commit/9dca2ffa5dfec843bfde15a3c61eacdfd3d38ecb), [68f2bba](https://github.com/4TUResearchData/djehuty/commit/68f2bbacd960aae7a7bbb185562033c78dc191d2), [ed0a39e](https://github.com/4TUResearchData/djehuty/commit/ed0a39e19ea25709cb577ecfb7f41e4d4e004433), [8f97591](https://github.com/4TUResearchData/djehuty/commit/8f975910f69b9e4f484eefaf59e02e7a9b5ca527), [ce43c45](https://github.com/4TUResearchData/djehuty/commit/ce43c4590a3668e10bc0826cd5925169d235cc7f), [a4b43cd](https://github.com/4TUResearchData/djehuty/commit/a4b43cdd778402ad890b48ad42b77f2965d377cc))
- Implement tiles property for IIIF Image API. ([e9453e1](https://github.com/4TUResearchData/djehuty/commit/e9453e1ec43514a2fc1a7a6256ee17203f38a82a))
- Implement `static-resources-cache` option. ([1529d96](https://github.com/4TUResearchData/djehuty/commit/1529d961aa833fb388809ebb02c6e2d0455411d4))

### Security

- Harden the `Content-Security-Policy` as an extra layer of defence against cross-site scripting. ([3c2c532](https://github.com/4TUResearchData/djehuty/commit/3c2c5329089a41d2f4637fed9c0c1de19c5669ef), [ce428d8](https://github.com/4TUResearchData/djehuty/commit/ce428d824c0f7e30a85054970f62fa0734011d26), [4a1abf6](https://github.com/4TUResearchData/djehuty/commit/4a1abf60e94e07ff6db748c447dc1ed1508a33a5), [da39ace](https://github.com/4TUResearchData/djehuty/commit/da39ace8eec25d3a4646b288c2d9156022fd7063), [1bcc4f9](https://github.com/4TUResearchData/djehuty/commit/1bcc4f92dbda97bd38328c2f00c843996d3c9418), [13c06ef](https://github.com/4TUResearchData/djehuty/commit/13c06ef7bd5465adeda52e8fff9fe8d0620547c1), [b5434f9](https://github.com/4TUResearchData/djehuty/commit/b5434f969275314f4180f28fcf88de1bf1b79c3b), [7a15707](https://github.com/4TUResearchData/djehuty/commit/7a157070a9ffcf62e5d0426dbc21ee405248a274), [9d84583](https://github.com/4TUResearchData/djehuty/commit/9d84583c80ec001f461bf113bfc52c5045bb3c39))

### Bugfixes

- Ensure ZIP files of Git repositories are bit-reproducible. ([586c304](https://github.com/4TUResearchData/djehuty/commit/586c3045883c2b13ebec1c6a7aa88f740b39f40e))
- Fix alignment of search results when viewed as a list. ([2463ebb](https://github.com/4TUResearchData/djehuty/commit/2463ebbcff89e8ddb18c06925b2dcfa6520af938))
- Document the institution API endpoints. ([fc27ddf](https://github.com/4TUResearchData/djehuty/commit/fc27ddf7ab963c964d7ebcbb2e2803f780de19e7))
- Show reviews for institutional reviewers based on the group rather than accounts. ([6ef0eca](https://github.com/4TUResearchData/djehuty/commit/6ef0eca6c4c498c651e25e3f178dd1dec9e1c91e))

### Technical debt

- Code clean-ups. ([02ce6b3](https://github.com/4TUResearchData/djehuty/commit/02ce6b383d2f83cbdb04daaa212f27f4dd0633ba), [a1e7c2f](https://github.com/4TUResearchData/djehuty/commit/a1e7c2fe62c0011a214fc7e7edb999ffade3463a), [1a3adcf](https://github.com/4TUResearchData/djehuty/commit/1a3adcfccc8f309d17815f00a51559bf75a9412a), [c61f272](https://github.com/4TUResearchData/djehuty/commit/c61f2724723965f4783a1af7ae86e3218e7bcce0), [9d6307a](https://github.com/4TUResearchData/djehuty/commit/9d6307afa163954ad496007306f65c921ea6773e), [a4e5b38](https://github.com/4TUResearchData/djehuty/commit/a4e5b38a75a019d09b6175a3fc485c16496a4c31), [e60e6f3](https://github.com/4TUResearchData/djehuty/commit/e60e6f3734bc8ec8d32b8d92d0fd375a57aa44e9), [51817a2](https://github.com/4TUResearchData/djehuty/commit/51817a2b540adb44bd1b1db8d17b90b3f20f529b), [96d3382](https://github.com/4TUResearchData/djehuty/commit/96d338254309ae683935fe9d423a59c0cc39cecd), [2de1e41](https://github.com/4TUResearchData/djehuty/commit/2de1e417fbc658b79e1f3ba6fb1406fc7cc7c044), [35afe28](https://github.com/4TUResearchData/djehuty/commit/35afe28e959f3275489223f028d8d33f2e91e2da))

## [v25.3]

The March release of 2025 consists of 57 commits made by 2 authors. This release contains various bugfixes, minor UI revisions, minor feature updates, and contains the foundation for an extra security layer to prevent cross-site scripting vulnerabilities. The release date slipped a couple of days because yours truly wanted to give last-minute changes a little bit of time to make sure no regressions occurred before formalizing the release.

### New features

- Implement API endpoints for reviewers. ([1de7f68](https://github.com/4TUResearchData/djehuty/commit/1de7f680840ec882752de1fe53004a4bed16f568), [038e931](https://github.com/4TUResearchData/djehuty/commit/038e931b96eeabb72d4f0c305c0dc0ee2afab696), [2f59635](https://github.com/4TUResearchData/djehuty/commit/2f5963553910929ef479eadeb1c770780fd8df93))
- Report number of search results in the `/v2/articles/search` endpoint. ([a8917a8](https://github.com/4TUResearchData/djehuty/commit/a8917a837e9d5d70a618ff50fd29bb7cc959febd))
- Add `SoftwareSourceCode` to RO-Crate output. ([79cf0b3](https://github.com/4TUResearchData/djehuty/commit/79cf0b32ada27780ef0efadc0d20556c8717eb84))

### UI revisions

- Revise the "Cite" and "Collect" buttons on landing pages. ([b0b9dbd](https://github.com/4TUResearchData/djehuty/commit/b0b9dbd1f21e1aec464985daff7c5af100bc5346))
- Remove the need for a "save URL" button in the dataset metadata form. ([a853085](https://github.com/4TUResearchData/djehuty/commit/a853085c98417bcfe8b50d0e41e56a61ef31456e))
- Revise the versions drop-down menu on landing pages. ([e5b89ce](https://github.com/4TUResearchData/djehuty/commit/e5b89ce23eec6e1284a22db4802d05e459f29454))
- Fix tile scaling on the main page for different zoom levels. ([7a30bfa](https://github.com/4TUResearchData/djehuty/commit/7a30bfa47ef1c3977180dcc4b0ec31f7ff06e89a))

### Security

- Addressed a Cross-Site-Scripting vulnerability in the search functionality. ([40b12a5](https://github.com/4TUResearchData/djehuty/commit/40b12a5597407a3d67eec5a5cb570d0725197d92))
- Only display e-mail address of authors to the creators of such records. ([05a56fa](https://github.com/4TUResearchData/djehuty/commit/05a56fa18367da28e2366a90e92a43af4639dc5f))

### Bugfixes

- Fix author ordering for collections. ([244017a](https://github.com/4TUResearchData/djehuty/commit/244017a014a4b4d36c8b4d21709996fdf24af635))
- Fix bug in cached responses in the IIIF Image API implementation. ([88d68c7](https://github.com/4TUResearchData/djehuty/commit/88d68c78783a654864e4264c6b60a01793d58e44))
- Fix bug with proportional scaling in the IIIF Image API implementation. ([05d5c7a](https://github.com/4TUResearchData/djehuty/commit/05d5c7a8550e63c395a75c73b873b1b70c08bedd))
- Fix various bugs with rendering HTML entities and tags. ([d3667ed](https://github.com/4TUResearchData/djehuty/commit/d3667ed8bcee0028ceee945351af1182d67d3e99), [3b19d7d](https://github.com/4TUResearchData/djehuty/commit/3b19d7de8c647be71708252c6de123a93fecc327), [08e4fc7](https://github.com/4TUResearchData/djehuty/commit/08e4fc77a90b780b491ca9aa701fa758b43f4a5a), [3a1f3dd](https://github.com/4TUResearchData/djehuty/commit/3a1f3dde5e0e72518c2860afeda8c45eca112e6f))
- Avoid a divide-by-zero situation with quota usage calculation. ([cefde15](https://github.com/4TUResearchData/djehuty/commit/cefde15ddb393507004e7f69d8c2658650a88fa2))
- Fix creating datasets with repeated fields using the v2 API. ([74fe025](https://github.com/4TUResearchData/djehuty/commit/74fe025dbc8b6369920ee7a5fe2f3cea35b2e358), [87127c1](https://github.com/4TUResearchData/djehuty/commit/87127c1f818110d68644e668388f1c61535f5525))
- Fix setting default fields when creating a dataset using the API. ([7f18338](https://github.com/4TUResearchData/djehuty/commit/7f183389d608121c46cd168cbe40681b72789f71))
- Fix returning Git statistics for empty Git repositories. ([be3630a](https://github.com/4TUResearchData/djehuty/commit/be3630a63cfc3f933be9b130b0825602d5898e98), [2cffe95](https://github.com/4TUResearchData/djehuty/commit/2cffe955a2f4a95afb56cb41016559fbce8bbc53), [c3227a7](https://github.com/4TUResearchData/djehuty/commit/c3227a768dd1cd476105f8a86e1de3a752af336f))

### Technical debt

- Work towards a stricter Content-Security-Policy by avoiding inline use of `style` attributes, `script` elements, and event handlers. ([b862fdf](https://github.com/4TUResearchData/djehuty/commit/b862fdf3d558e9ef030f36ce34d2564999fd94c6), [18b3bbe](https://github.com/4TUResearchData/djehuty/commit/18b3bbe3e721f0154365fb0ed1252620b516fe8d), [f08542e](https://github.com/4TUResearchData/djehuty/commit/f08542ecb8f554950bd8387b01b16640cfc70935), [1c248a1](https://github.com/4TUResearchData/djehuty/commit/1c248a1e238b0fc4bce3766fb7a196d631beec95), [99cf348](https://github.com/4TUResearchData/djehuty/commit/99cf348f833b2180425778f900d280d83706dee1), [7524bbb](https://github.com/4TUResearchData/djehuty/commit/7524bbbd26f4ecee67165d44437b2ad41f1d5919), [4d66963](https://github.com/4TUResearchData/djehuty/commit/4d6696335e3fb8a2e01d4b3b5d9176b70c8190be))
- Avoid hard-coded versions in the documentation for the RPM download links. ([21be87d](https://github.com/4TUResearchData/djehuty/commit/21be87dc0efdf5615eefe339ee1ae9c67df6e0c2))
- Avoid repetitive text in the documentation by using macros. ([088f8a1](https://github.com/4TUResearchData/djehuty/commit/088f8a13cf79b47adb731b3d24c672695198c863), [f3dc9c8](https://github.com/4TUResearchData/djehuty/commit/f3dc9c8cd6a84af0c830fcc905d73eaef03828bc))
- Build Docker images with C development libraries to work around "xmlsec" build issues. ([2c03cb3](https://github.com/4TUResearchData/djehuty/commit/2c03cb3cb02bfc85279986f7508291349bf5c609))

## [v25.2]

The February release of 2025 consists of 75 commits made by 2 authors. The major new features in this release are initial support for RO-Crate and direct support for S3 buckets. The release was delayed to include an important security fix for a Cross-Site-Scripting vulnerability found by Aaron Liebig. Many thanks for reporting and assisting in resolving this vulnerability.

### New features

- Implement initial support for RO-Crates. ([5ffee87](https://github.com/4TUResearchData/djehuty/commit/5ffee87a7b9cfefacea984deb4c78f5007581e8e), [96ee261](https://github.com/4TUResearchData/djehuty/commit/96ee261fff36d08e7a2bd2f882a7a7e98d434c75))
- Implement support for S3 buckets via `boto3`. ([1077e25](https://github.com/4TUResearchData/djehuty/commit/1077e2503c1e9e338849c5dee250a1e6483137b4), [67fe48d](https://github.com/4TUResearchData/djehuty/commit/67fe48dbc538d2f00bf687504451e60611021287), [2e5394b](https://github.com/4TUResearchData/djehuty/commit/2e5394b417518efbff5accbbe06f65cf7ba896cb), [09e20e4](https://github.com/4TUResearchData/djehuty/commit/09e20e40551404e0957f1fd2f742ffa156442294), [30209a7](https://github.com/4TUResearchData/djehuty/commit/30209a7544a35d2da700e8f02d86f30bcb651082), [7e6d147](https://github.com/4TUResearchData/djehuty/commit/7e6d147fce19329126c91f2a056070d54e1b093f))
- Implement ability to extract/replay log entries. ([a5a2c09](https://github.com/4TUResearchData/djehuty/commit/a5a2c090389776346944b47554c129f4e686f97e))

### Security

- Addressed a Cross-Site-Scripting vulnerability. ([38e89a0](https://github.com/4TUResearchData/djehuty/commit/38e89a0c8ef351bdb524ff8bcb30b44b3ba8d04f))

### Bugfixes

- Improve rendering for accessibility. ([a3e456c](https://github.com/4TUResearchData/djehuty/commit/a3e456cf172c52b41b071133d9d71883e606c786), [7cb7654](https://github.com/4TUResearchData/djehuty/commit/7cb7654fcb751cd303bf447abde95a7b57f36d7c), [11bba95](https://github.com/4TUResearchData/djehuty/commit/11bba959809595d1fc233be6ddd3cba4575a97fc), [c74ef45](https://github.com/4TUResearchData/djehuty/commit/c74ef45f1523a4e0a4905021a31996a40e4ced97))
- Apply user interface updates. ([b2c213a](https://github.com/4TUResearchData/djehuty/commit/b2c213ac9db2d306c8c874c0c8d60367414ba33b), [3f13e0c](https://github.com/4TUResearchData/djehuty/commit/3f13e0c7592125911e9d1dfe442c13c80f2e8c1b), [98606df](https://github.com/4TUResearchData/djehuty/commit/98606dfcc2e8ddf5d8574f7476b13dd688c314cf), [858f7b7](https://github.com/4TUResearchData/djehuty/commit/858f7b7aa5dca16bf3a1043e581f16b42951a569), [d4db446](https://github.com/4TUResearchData/djehuty/commit/d4db446034d81d9961ea2e4d888a1d685dbde2ab), [c327f19](https://github.com/4TUResearchData/djehuty/commit/c327f196f6f2eed3cbbad4d1f3c2136a3cb5898c), [2210705](https://github.com/4TUResearchData/djehuty/commit/22107051ea5a31a8c3e5488f59936baee782b7a1), [c87550c](https://github.com/4TUResearchData/djehuty/commit/c87550cc5a176c0d9b706f6da6ee8de2c907a83d), [6642dcf](https://github.com/4TUResearchData/djehuty/commit/6642dcf94bd118659cd0541485dbc032b3497561))
- Enhance the documentation. ([57192bb](https://github.com/4TUResearchData/djehuty/commit/57192bbb83aec6512dbcbdf4c26203ebe18fe099), [3a864f0](https://github.com/4TUResearchData/djehuty/commit/3a864f07a09e9d16997208b5cb32b6aedc7c18e4), [be65be3](https://github.com/4TUResearchData/djehuty/commit/be65be335b4807bedbc89f6b1ed5683969001a3a), [ea4e623](https://github.com/4TUResearchData/djehuty/commit/ea4e623dbe2dd66091595cdb551cb6a32e175c75), [1c6267e](https://github.com/4TUResearchData/djehuty/commit/1c6267ec4e4c21c66344b3ad1481049743542259), [8d4d812](https://github.com/4TUResearchData/djehuty/commit/8d4d81266a2efc210d74bbe5e923821fb9cd278d))
- Show precise error messages when input validation fails in the edit-dataset and edit-collection forms. ([bfd2110](https://github.com/4TUResearchData/djehuty/commit/bfd2110f7a5de061cc9921ef4c184be433fbbab3))

### Technical debt

- Remove `urllib3` as explicit dependency. ([672eaff](https://github.com/4TUResearchData/djehuty/commit/672eaff0c058b3e71dabed0161faf505a5beb141))
- Prevent comments in query templates from being sent to the SPARQL endpoint. ([9ac7035](https://github.com/4TUResearchData/djehuty/commit/9ac703556e8f20a36c1fda6f5b77e165695e9001))

## [v25.1]

The January release of 2025 consists of 85 commits made by 3 authors. In this release we included an RPM package for Enterprise Linux 9. This RPM depends on packages in the [Extra Packages for Enterprise Linux (EPEL) repository](https://docs.fedoraproject.org/en-US/epel/).

### New features

- CodeMeta API output is more complete. ([91ed59d](https://github.com/4TUResearchData/djehuty/commit/91ed59d8650f70022131ede59d388bb1a5b76cd0), [860edfe](https://github.com/4TUResearchData/djehuty/commit/860edfec55ffa24be3609bc24c87a78e70587236), [3f150a2](https://github.com/4TUResearchData/djehuty/commit/3f150a246a4978d51df0ab658cba42c78a3b26a2), [5daa47e](https://github.com/4TUResearchData/djehuty/commit/5daa47e5f97a39cf2dc27eceb8314de0d0284b62))
- A second port to bind the web service on can now be configured. ([dff68a6](https://github.com/4TUResearchData/djehuty/commit/dff68a6d6bbf3f7548803857deeb1adb6cf9f320))
- Enable searching by author. ([18a242f](https://github.com/4TUResearchData/djehuty/commit/18a242fcde0f0bfa6036021c20d4eca91602d5a8), [fe09578](https://github.com/4TUResearchData/djehuty/commit/fe09578657d71894cec45cad36b4a62c10165a8b))
- Enable institution reviewing. ([cbd1092](https://github.com/4TUResearchData/djehuty/commit/cbd1092cccfacaf8d3191d1130fc1b34154b555b), [cb67f83](https://github.com/4TUResearchData/djehuty/commit/cb67f83bfa4749c3c468b430efe82f3fb4c34efc))
- Improve indexability by search engines. ([cc58483](https://github.com/4TUResearchData/djehuty/commit/cc58483902f0760673c2a91567991b18829b112a), [20fe6fd](https://github.com/4TUResearchData/djehuty/commit/20fe6fd9a5c6952af9368eae00755cc248c3c0a1))

### Bugfixes

- Related versions of a dataset are communicated to DataCite. ([1539117](https://github.com/4TUResearchData/djehuty/commit/1539117be2a7679bafa5a94366f79a832bd759c1))
- HTML output of the documentation is responsive to browser widths. ([934ed93](https://github.com/4TUResearchData/djehuty/commit/934ed9310f1153960b95aff4944a0a729d153549))
- Restore ability to create new collection versions. ([545de47](https://github.com/4TUResearchData/djehuty/commit/545de472c734161d223d94aa61b0d025eea07fec))
- Display embargoed datasets in the search results. ([c86dcf8](https://github.com/4TUResearchData/djehuty/commit/c86dcf85bee8af42988346cc12511341f1d3c6fc))
- Fixed building RPM packages. ([1f629fa](https://github.com/4TUResearchData/djehuty/commit/1f629fa0d0ea5acbb45b1ea5652f9cfe8bc431f3), [e4c1057](https://github.com/4TUResearchData/djehuty/commit/e4c10571a8da9c6b5c63e48d3bd1bce700ab0311))
- Fixed HTTP `PUT` behavior for `/v2/account/collections/<id>/articles`. ([107ea69](https://github.com/4TUResearchData/djehuty/commit/107ea693e170689b83213e668f9e75b59f9348c3))

### Technical debt

- Unified the development environment instructions between GNU/Linux, Windows and macOS. ([8921d35](https://github.com/4TUResearchData/djehuty/commit/8921d35c1a0909e331b4737b6c0bb6713fb77743), [ca9b583](https://github.com/4TUResearchData/djehuty/commit/ca9b5831c19948f098106917c34bc4ff383543d2))
- Run-time configurable properties are stored in a separate module. ([a8e353d](https://github.com/4TUResearchData/djehuty/commit/a8e353db6e29342adb038950eacf350e89dda7bf))
- Improve error handling. ([bdf77ed](https://github.com/4TUResearchData/djehuty/commit/bdf77edd810bb9d22c111b11e34e265c3e286f31), [23c3b53](https://github.com/4TUResearchData/djehuty/commit/23c3b53d297b11bacab08d2436b723637773a78d), [609c986](https://github.com/4TUResearchData/djehuty/commit/609c9864e357101f39e0dfb8cfc0b045889d9d17))
- Embed simplified 'zipfly'. ([0fe0904](https://github.com/4TUResearchData/djehuty/commit/0fe0904a2aa25fc19094ee2c57a1b1d6fda4b4ad))

## [v24.12]

### New features

- Add specific logging for when the server would respond an HTTP 500 error. ([1dcd141](https://github.com/4TUResearchData/djehuty/commit/1dcd141f7c75e82a5f970d0ac8ddba7e8915bf9c))

### Bugfixes

- Fix a problem with downloading Git repositories as ZIP. ([a8c2da4](https://github.com/4TUResearchData/djehuty/commit/a8c2da4c544b10a493d67c515a5fca191222ba29))
- Avoid returning an internal server error when using paging in the API. ([2629ef5](https://github.com/4TUResearchData/djehuty/commit/2629ef56ff43946067edf7e147f48867830691f6))
- Fix lay-out bug on the landing pages. ([a3ff6a5](https://github.com/4TUResearchData/djehuty/commit/a3ff6a54ee80359ad3d2299e968ab28766b86505))
- Fix bug when filtering on groups in the API. ([187f434](https://github.com/4TUResearchData/djehuty/commit/187f4344f5d0e50bcf7063f28dda9bfccc8229ae))

### Technical debt

- Refactor parts of the codebase. ([0370836](https://github.com/4TUResearchData/djehuty/commit/0370836d5bdff62f04f5815893658284aff3ca48), [dd7602a](https://github.com/4TUResearchData/djehuty/commit/dd7602a66691840ffe6c2d444a36dd4256c23627), [aa8eda2](https://github.com/4TUResearchData/djehuty/commit/aa8eda2fc0b5cf65cd38d4002d358e65312a845d), [3fb5163](https://github.com/4TUResearchData/djehuty/commit/3fb51635c82ad612681db5a3244d93e62cd8f616), [dd6ccca](https://github.com/4TUResearchData/djehuty/commit/dd6ccca45a7505b96e002a2bb79fc75b5384570c), [58c1fce](https://github.com/4TUResearchData/djehuty/commit/58c1fcedcec678d27c1d0daf9559dfab45fdb8f6))
- Reduce build-system files. ([e73966f](https://github.com/4TUResearchData/djehuty/commit/e73966fede6e1e2fc8ea2256f107b650a23400a0))
- Bump the minimal required Python version to 3.9. ([208c7e0](https://github.com/4TUResearchData/djehuty/commit/208c7e08f6162fd78a456079e079d5f609f67e68))
