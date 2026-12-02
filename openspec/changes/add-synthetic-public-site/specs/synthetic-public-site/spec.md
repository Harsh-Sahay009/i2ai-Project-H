## ADDED Requirements

### Requirement: Synthetic project folder
`itemizer public-root DIR` SHALL write a project folder whose dataset, split, scan, category examples, worked examples and sample are all synthetic, and that passes the same project checks as the team's own. It SHALL keep runs and uploads already in the folder and SHALL refuse a folder whose settings do not mark it as synthetic.

#### Scenario: First build
- **WHEN** an operator runs `itemizer public-root DIR` on an empty folder
- **THEN** the folder loads as a project, its split has a 200-note TEST set, and its settings name the synthetic source

#### Scenario: Another project in the way
- **WHEN** the folder already holds settings that are not marked synthetic, or is the checkout itself
- **THEN** nothing is written and a plain message says why

### Requirement: Serve another folder
`itemizer ui --root DIR` SHALL serve the site from DIR, and every run, upload and download SHALL come from DIR's data root.

#### Scenario: Public folder
- **WHEN** the site runs with `--root` on a synthetic folder
- **THEN** Runs & KPIs lists only runs made in that folder

### Requirement: Sample export in one click
The Itemize page SHALL offer the synthetic sample export as an upload in one click and as a download. The sample SHALL have the same bytes every time it is written, and the privacy scan SHALL flag none of its notes.

#### Scenario: Visitor without an export
- **WHEN** a visitor presses "Use the sample export"
- **THEN** the pre-check for the sample opens, a run on it finishes, and Runs & KPIs lists it as the synthetic sample
