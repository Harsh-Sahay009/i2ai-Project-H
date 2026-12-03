## ADDED Requirements

### Requirement: Runs on Windows
The package SHALL load and run on Windows: no module SHALL import `fcntl` unconditionally, and a missing `git` SHALL NOT stop a command or a page.

#### Scenario: No fcntl
- **WHEN** the command line, the site and the algorithm comparison load where `fcntl` does not exist
- **THEN** they load, and the spend ledger is locked with `msvcrt`

#### Scenario: No git
- **WHEN** `git` is not on the PATH
- **THEN** the data folder is used and the run records `no-git`

### Requirement: Same bytes on every machine
Every text file SHALL be checked out with LF on every machine, and every text file the package reads or writes SHALL be UTF-8.

#### Scenario: Windows checkout
- **WHEN** the repo is cloned with `core.autocrlf=true`
- **THEN** the committed sample and the synthetic set match what their generators write
