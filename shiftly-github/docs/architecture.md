# Architecture

Paste these into mermaid.live to export images for the PPT.

## Application

```mermaid
flowchart LR
  subgraph Web and installed app
    Shell --> A[Shift MFE]
    Shell --> B[Leave MFE]
    Shell --> C[Expense MFE]
  end
  Shell -->|REST| BFF[FastAPI BFF<br/>role checks, logs, alerts]
  BFF --> SQL[(SQLite / Postgres<br/>records, outbox, change log)]
  BFF --> Cache[(Memory / Redis<br/>roster)]
  BFF --> M[(MongoDB<br/>receipts, audit)]
  SQL -->|relay: outbox + trigger rows| K[[Kafka]]
  K --> Consumer
  Consumer -->|server push| Shell
```

## Events and change data capture

```mermaid
sequenceDiagram
  participant U as App or direct database edit
  participant DB as SQL database
  participant R as Relay
  participant K as Kafka
  participant S as Signed-in screens
  U->>DB: Change (outbox row in the same transaction; trigger writes cdc_log)
  R->>DB: Read unsent rows
  R->>K: shiftly.events, shiftly.cdc
  K->>S: Consumer pushes to the roles that should know
```

## Legacy payroll integration

```mermaid
sequenceDiagram
  participant P as Payroll user
  participant B as BFF
  participant A as SOAP adapter
  participant L as On-prem Java/SOAP HRMS
  P->>B: Export approved hours and reimbursements
  B->>A: Rows from relational DB
  A->>L: SubmitPayrollBatch (SOAP 1.1 over VPN)
  L-->>A: Acknowledgement or fault
```

The VPN, retries and fault handling are design proposals and are not built yet.
The XML shape is made up: replace it with the real WSDL if you are given one.
