## ADDED Requirements

### Requirement: Choose the algorithm per run
A run SHALL use the pipeline unless the agent is chosen, on the Itemize page or with `itemizer run --algorithm`. Both SHALL call the same function, and the run manifest, workbook, run page and Runs & KPIs list SHALL show the algorithm and model.

#### Scenario: Default
- **WHEN** a user uploads an export and starts a run without changing the choice
- **THEN** the run is a pipeline run and its id is the one it would have had before the choice existed

#### Scenario: Agent run
- **WHEN** a user chooses the agent and starts the run
- **THEN** every note is read by the agent with all guards on, rows and the workbook come from the shared code, and the run page shows "Agent"

#### Scenario: Unknown algorithm
- **WHEN** a request names another algorithm
- **THEN** it is refused with a plain message before any call

### Requirement: Estimate by algorithm
The precheck SHALL estimate the chosen algorithm's cost: the pipeline's from its token model, the agent's from the mean tokens per note measured in the comparison, priced at the chosen model's rates.

#### Scenario: Switching the choice
- **WHEN** the user switches from Pipeline to Agent on the precheck
- **THEN** the number of notes needing a run and the estimate are the agent's

### Requirement: Agent batch caching
Each finished agent run SHALL be stored per note, and a failed call or a spent budget SHALL NOT be stored.

#### Scenario: Interrupted run
- **WHEN** a run stops part way and is started again
- **THEN** finished notes come from the store at no cost and only the rest are run

### Requirement: Head-to-head on the reference
`itemizer compare-algorithms` SHALL run both algorithms on the 200-note reference identified by SHA-256 with one model and the benchmark scorer, stop new calls at its cap, and write only aggregates, note ids and category/amount values.

#### Scenario: Another reference
- **WHEN** the reference file differs from the recorded SHA-256
- **THEN** the command stops before any call
