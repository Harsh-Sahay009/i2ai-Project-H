## ADDED Requirements

### Requirement: Every export follows the recorded scan decision
An export other than the dataset file SHALL be sent to an external model under the decision recorded on the dataset's scan: with `accept` its flagged notes SHALL be sent, and with `exclude_flagged` they SHALL stay on this machine and their rows SHALL go to Review. A dataset class of `client_confidential` MUST still send nothing out.

#### Scenario: Flagged export under accept
- **WHEN** the scan flags a note in another export and the recorded decision is `accept`
- **THEN** the run sends that note like any other

#### Scenario: Flagged export under exclude_flagged
- **WHEN** the scan flags a note in another export and the recorded decision is `exclude_flagged`
- **THEN** that note is not sent and its row goes to Review

### Requirement: The dataset file is found by its content
When the dataset file is not under its configured name, the project SHALL use a workbook in the project folder or among the page's uploads whose content matches the split, under any name. When none matches, the stop SHALL say how to bring the file back.

#### Scenario: Renamed on disk
- **WHEN** the dataset file has been renamed in the project folder
- **THEN** every command and the page use it as the dataset file

#### Scenario: Uploaded under another name
- **WHEN** the project folder has lost its copy and the dataset file is uploaded on the page under another name
- **THEN** the check page offers the run with the full KPIs

#### Scenario: Fresh clone
- **WHEN** neither the dataset file nor the split is present
- **THEN** the stop names the configured file and points to `itemizer public-root`
