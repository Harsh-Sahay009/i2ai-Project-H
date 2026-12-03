## ADDED Requirements

### Requirement: A fresh install itemizes any workbook
Itemizing an uploaded or named workbook SHALL need only the files Git carries and a key. Without the team's dataset and its `data/bootstrap` files, the check and the run SHALL work in both modes: no note is held back, the data class alone decides whether text may go to an external model, and the pipeline SHALL use the synthetic worked examples that carry their own text. Only the accuracy evaluation SHALL need the dataset.

#### Scenario: Fresh clone, pipeline
- **WHEN** a folder holds only the files Git carries and a workbook is uploaded under any name
- **THEN** the check page offers the run and the pipeline itemizes it with the synthetic worked examples

#### Scenario: Fresh clone, agent
- **WHEN** a folder holds only the files Git carries and the agent is chosen
- **THEN** the run itemizes the workbook with no dataset

#### Scenario: Confidential folder
- **WHEN** the folder has no dataset and its data class is `client_confidential`
- **THEN** nothing is sent to an external model

#### Scenario: Evaluation without the dataset
- **WHEN** a command that measures accuracy runs in a folder without the dataset
- **THEN** it stops and says that only the accuracy evaluation needs the dataset and the data folder
