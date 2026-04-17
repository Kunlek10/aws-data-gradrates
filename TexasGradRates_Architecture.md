# Texas Graduate Rates Data Pipeline - Architecture Plan

---

## Executive Summary

The Texas Graduate Rates Data Pipeline is a fully serverless, event-driven AWS data platform designed to ingest, transform, and visualize public school graduation rate data published annually by the Texas Education Agency (TEA). The platform follows a medallion (multi-zone) data lake architecture pattern, progressing data through raw, processed, and curated zones before surfacing insights through Amazon QuickSight dashboards.

The system is architected for low operational overhead, cost efficiency, and auditability — critical requirements for a public-sector analytics workload where data volumes are modest but data integrity, traceability, and long-term trend analysis are paramount. Infrastructure is managed entirely through AWS CloudFormation nested stacks with a GitHub Actions CI/CD pipeline providing OIDC-authenticated, lint-validated, and tested deployments.

The architecture addresses five primary non-functional requirements: security (KMS encryption, least-privilege IAM, OIDC), reliability (S3 durability, multi-AZ Lambda/Glue, SNS/CloudWatch monitoring), performance (SPICE-cached QuickSight, Parquet columnar storage, Athena partitioned queries), maintainability (IaC, modular stacks, GitHub Actions), and scalability (serverless compute, S3-based storage with no capacity planning).

This document covers the complete architectural blueprint, component relationships, data flows, security boundaries, phased development roadmap, NFR analysis, and risk register.

---

## System Context

```mermaid
C4Context
    title System Context Diagram - Texas Graduate Rates Pipeline

    Person(analyst, "Policy Analyst / Researcher", "Reviews graduation trend dashboards, exports data for reporting")
    Person(admin, "Platform Administrator", "Manages IAM, monitors pipeline health, deploys via CI/CD")

    System(pipeline, "Texas Grad Rates Pipeline", "Serverless AWS data pipeline that ingests TEA graduation data, transforms it through a 3-zone data lake, and serves analytics via QuickSight")

    System_Ext(tea, "Texas Education Agency Website (tea.texas.gov)", "Publishes annual CSV/Excel graduation rate reports for districts and campuses")
    System_Ext(github, "GitHub / GitHub Actions", "Source control and CI/CD orchestration with OIDC-based AWS authentication")
    System_Ext(quicksight, "Amazon QuickSight", "Managed BI service rendering dashboards from SPICE-cached datasets")

    Rel(analyst, pipeline, "Views dashboards, runs ad-hoc Athena queries", "HTTPS / QuickSight UI")
    Rel(admin, pipeline, "Deploys stacks, monitors alarms, manages secrets", "AWS Console / CLI / GitHub Actions")
    Rel(admin, github, "Pushes code, triggers workflows", "Git / HTTPS")
    Rel(pipeline, tea, "Scrapes annual graduation rate files (CSV/Excel)", "HTTPS outbound")
    Rel(github, pipeline, "Deploys CloudFormation stacks via OIDC role assumption", "AWS API / HTTPS")
    Rel(pipeline, quicksight, "Provides Athena workgroup + curated Parquet datasets", "AWS internal")
    Rel(quicksight, analyst, "Serves interactive dashboards with SPICE cache", "HTTPS")
```

### System Context Explanation

**Overview**

The system context establishes the three primary human actors and four system boundaries relevant to the Texas Graduate Rates Pipeline. The pipeline itself is the central system, sitting between an external public data source (TEA website) and internal consumers (analysts, administrators, QuickSight). GitHub Actions functions as both a delivery mechanism and a trust boundary for infrastructure changes.

**Key Components**

- Texas Education Agency (TEA): The authoritative external data source. Publishes annual graduation rate files in CSV and Excel formats on a public HTTPS endpoint. This system has no API — the pipeline must perform scheduled HTTP file retrieval.
- Texas Grad Rates Pipeline: The full AWS-hosted platform encompassing Lambda functions, S3 data lake, Glue ETL, Athena, CloudWatch, and SNS. Acts as both a data engineering platform and an analytics serving layer.
- GitHub / GitHub Actions: The source of truth for all infrastructure and application code. CI/CD workflows use OIDC federation to assume a scoped AWS IAM role — no long-lived credentials are stored in GitHub secrets.
- Amazon QuickSight: An external managed BI service that connects to Athena workgroup outputs and SPICE-caches datasets for fast dashboard rendering.
- Policy Analyst / Researcher: The primary end-user persona. Consumes pre-built QuickSight dashboard sheets and may issue ad-hoc Athena queries for deeper exploration.
- Platform Administrator: The operational persona. Responsible for deploying CloudFormation stacks, responding to CloudWatch alarms, rotating credentials, and maintaining the GitHub Actions workflows.

**Relationships**

The pipeline pulls data from TEA on a scheduled cadence (EventBridge cron). It does not receive push events from TEA. GitHub Actions pushes infrastructure changes to AWS via OIDC-authenticated API calls. QuickSight pulls from Athena, which in turn queries Parquet files in S3. Analysts consume QuickSight exclusively; they do not interact with raw S3 or Glue directly.

**Design Decisions**

The decision to treat QuickSight as an external system (rather than an internal component) reflects its managed-service nature — it operates outside the VPC, is billed separately, and has its own identity model. OIDC authentication for GitHub Actions was chosen over IAM user credentials to eliminate the risk of long-lived key exposure in CI/CD pipelines.

**NFR Considerations**

From a security standpoint, the context diagram reveals two key trust boundaries: the public internet boundary (TEA scraping) and the CI/CD deployment boundary (GitHub Actions). Both are minimized to least-privilege outbound/inbound patterns. The analyst access path through QuickSight avoids direct S3 or Athena exposure to end users.

**Trade-offs**

Using a scheduled pull model (rather than a push/webhook from TEA) means the pipeline is dependent on TEA's URL structure and file naming conventions remaining stable. Any TEA website redesign could break ingestion without warning. A more resilient alternative would be a TEA data API, but none currently exists.

**Risks and Mitigations**

- TEA website structure changes could break Lambda extraction. Mitigation: CloudWatch alarms on Lambda errors and SNS notifications to administrators.
- QuickSight SPICE refresh failures are silent to end users. Mitigation: QuickSight dataset refresh failure alerts via CloudWatch Events.

---

## Architecture Overview

### Architectural Patterns Applied

| Pattern | Application in This System |
|---|---|
| Medallion / Multi-Zone Data Lake | S3 raw → processed → curated zones with progressive data quality |
| Event-Driven Architecture | S3 EventBridge events trigger Lambda Orchestrator; EventBridge cron triggers Extractor |
| Serverless Compute | Lambda for orchestration logic; Glue for ETL — no EC2 instances to manage |
| Lake House Architecture | S3 as storage foundation with Glue Data Catalog enabling SQL access via Athena |
| Infrastructure as Code (IaC) | All resources defined in 5 CloudFormation nested stacks |
| GitOps | GitHub Actions as the single deployment mechanism; no manual console deployments in production |
| Least-Privilege IAM | Dedicated execution roles per Lambda and Glue job with scoped S3, KMS, and Glue permissions |

### Why Serverless + Lake House?

The combination of serverless compute (Lambda, Glue) and a lake house architecture (S3 + Glue Catalog + Athena) is the correct choice for this workload for the following reasons:

**Data Volume Characteristics:** TEA graduation rate datasets are published once per year and cover approximately 1,200 Texas school districts and 9,000 campuses. Annual files are on the order of megabytes, not terabytes. A traditional data warehouse (Redshift provisioned cluster) would be significantly over-engineered and cost-prohibitive for this volume.

**Operational Simplicity:** Lambda and Glue require zero server management. There are no clusters to size, patch, or maintain. This is appropriate for a dataset that is refreshed annually with a low-frequency query pattern.

**Cost Model Alignment:** Serverless pricing (per-invocation for Lambda, per-DPU-hour for Glue, per-TB-scanned for Athena) aligns directly with the workload's intermittent, bursty nature. The pipeline may run only once or twice per year for ingestion, with periodic Athena queries in between.

**Auditability and Lineage:** The S3 multi-zone architecture provides a complete, immutable audit trail. Raw files are preserved indefinitely, allowing any processed or curated output to be re-derived from the original source data. This is critical for public-sector data transparency.

**Query Flexibility:** Athena's named queries and the Glue Data Catalog allow both pre-defined analytical queries (statewide trends, district comparison, demographic breakdown, YOY delta) and ad-hoc SQL exploration without requiring data movement or loading.

---

## Component Architecture

```mermaid
graph TB
    subgraph External["External Systems"]
        TEA["TEA Website\ntea.texas.gov\nCSV / Excel Files"]
        GH["GitHub\nSource Control\n+ OIDC Trust"]
    end

    subgraph CICD["CI/CD Layer"]
        GHA["GitHub Actions\nWorkflow Runner\ncfn-lint + unit tests + deploy"]
        CFN["CloudFormation\n5 Nested Stacks"]
    end

    subgraph Ingestion["Ingestion Layer"]
        EB_CRON["EventBridge\nAnnual Cron Rule"]
        LAMBDA_EXT["Lambda: Extractor\nPython 3.12\nHTTPS fetch + S3 upload"]
    end

    subgraph Storage["S3 Data Lake (3 Zones)"]
        S3_RAW["S3: Raw Zone\nraw/tea_raw/{year}/{report_type}/\nCSV + Excel\nKMS + Versioned"]
        S3_PROC["S3: Processed Zone\nprocessed/tea_cleaned/\nyear=X/report_type=Y/\nParquet + KMS"]
        S3_CUR["S3: Curated Zone\ncurated/tea_analytics/{table}/\nParquet + KMS"]
    end

    subgraph Orchestration["Orchestration Layer"]
        EB_S3["EventBridge S3 Rule\nraw zone PUT events"]
        LAMBDA_ORCH["Lambda: Orchestrator\nPython 3.12\nGlue job trigger logic"]
    end

    subgraph ETL["ETL Layer (AWS Glue)"]
        GLUE1["Glue ETL Job 1\nraw → processed\nPySpark: schema normalization\nParquet output"]
        GLUE2["Glue ETL Job 2\nprocessed → curated\nPySpark: multi-year aggregation\n3 analytics tables"]
        CRAWL_RAW["Glue Crawler: Raw"]
        CRAWL_PROC["Glue Crawler: Processed"]
        CRAWL_CUR["Glue Crawler: Curated"]
        CATALOG["Glue Data Catalog\ntx_graduation_rates_db\nTable definitions per zone"]
    end

    subgraph Query["Query & Analytics Layer"]
        ATHENA["Amazon Athena\nWorkgroup\n4 Named Queries"]
        QS["Amazon QuickSight\nSPICE Datasets\n4 Dashboard Sheets"]
    end

    subgraph Observability["Observability Layer"]
        CW["CloudWatch\nMetrics + Alarms\nLogs (Lambda, Glue)"]
        SNS["SNS Topic\nAlert Notifications\n(email / ops channel)"]
    end

    subgraph IAM["Identity & Access Layer"]
        KMS["AWS KMS\nCustomer Managed Key\nS3 + Glue encryption"]
        ROLES["IAM Roles\nLambda Exec Role\nGlue Exec Role\nAthena Role\nGitHub OIDC Role"]
    end

    GH -->|OIDC token| GHA
    GHA -->|cfn deploy| CFN
    CFN -->|provisions| Storage
    CFN -->|provisions| Ingestion
    CFN -->|provisions| Orchestration
    CFN -->|provisions| ETL
    CFN -->|provisions| Query

    EB_CRON -->|invokes| LAMBDA_EXT
    TEA -->|HTTPS fetch| LAMBDA_EXT
    LAMBDA_EXT -->|PutObject| S3_RAW

    S3_RAW -->|S3 event| EB_S3
    EB_S3 -->|invokes| LAMBDA_ORCH
    LAMBDA_ORCH -->|StartJobRun| GLUE1
    GLUE1 -->|reads| S3_RAW
    GLUE1 -->|writes Parquet| S3_PROC
    LAMBDA_ORCH -->|StartJobRun| GLUE2
    GLUE2 -->|reads| S3_PROC
    GLUE2 -->|writes Parquet| S3_CUR

    CRAWL_RAW -->|crawls| S3_RAW
    CRAWL_PROC -->|crawls| S3_PROC
    CRAWL_CUR -->|crawls| S3_CUR
    CRAWL_RAW -->|updates| CATALOG
    CRAWL_PROC -->|updates| CATALOG
    CRAWL_CUR -->|updates| CATALOG

    ATHENA -->|queries via catalog| CATALOG
    ATHENA -->|scans| S3_CUR
    QS -->|SPICE import from| ATHENA

    LAMBDA_EXT -->|metrics/logs| CW
    LAMBDA_ORCH -->|metrics/logs| CW
    GLUE1 -->|job metrics| CW
    GLUE2 -->|job metrics| CW
    CW -->|alarm actions| SNS

    KMS -->|encrypts| S3_RAW
    KMS -->|encrypts| S3_PROC
    KMS -->|encrypts| S3_CUR
    ROLES -->|assumed by| LAMBDA_EXT
    ROLES -->|assumed by| LAMBDA_ORCH
    ROLES -->|assumed by| GLUE1
    ROLES -->|assumed by| GLUE2
```

### Component Architecture Explanation

**Overview**

The component architecture is organized into eight logical layers: External Systems, CI/CD, Ingestion, Storage, Orchestration, ETL, Query/Analytics, Observability, and Identity/Access. Each layer has clear boundaries and communicates with adjacent layers through well-defined interfaces (EventBridge rules, S3 events, Glue job APIs, Athena catalog).

**Key Components**

- Lambda Extractor: The sole entry point for external data. Runs on an EventBridge annual cron schedule, fetches TEA files over HTTPS, and writes raw bytes to S3 without transformation. Keeping extraction separate from transformation ensures that raw data is always preserved exactly as received from TEA.
- Lambda Orchestrator: A thin controller that reacts to S3 PUT events on the raw zone and triggers the appropriate Glue ETL jobs in sequence. This decouples ingestion from transformation — a new file in the raw zone automatically initiates the full ETL pipeline.
- Glue ETL Job 1 (raw→processed): Performs schema normalization across multi-year TEA files that may have inconsistent column names, data types, or encodings. Outputs partitioned Parquet for efficient downstream processing.
- Glue ETL Job 2 (processed→curated): Executes multi-year aggregation logic to produce three analytics-ready tables. This is the most complex transformation in the pipeline and is the primary candidate for future enhancement.
- Glue Data Catalog: The central metadata store. All three Glue Crawlers write schema and partition metadata here, enabling Athena to query S3 data as structured tables without manual DDL.
- Athena: Provides SQL access to the curated zone via the Glue Catalog. Four named queries encode the most common analytical access patterns. Query results are written to a designated S3 prefix.
- QuickSight SPICE: Imports Athena query results into an in-memory cache, enabling sub-second dashboard response times without re-scanning S3 on every user interaction.

**Relationships**

The data lineage flows strictly left-to-right through the zones: TEA → Raw → Processed → Curated → Athena → QuickSight. No component reads from a zone downstream of its own writes. The Glue Crawlers maintain the catalog independently of the ETL jobs — crawler runs can be scheduled separately to pick up schema changes.

**Design Decisions**

The Orchestrator Lambda was introduced as an intermediary between S3 events and Glue job invocations rather than triggering Glue directly from EventBridge. This provides a code-level place to implement conditional logic (e.g., skip job if file already processed, handle partial uploads, route different report types to different jobs) without coupling that logic to EventBridge rule syntax.

**NFR Considerations**

All S3 zones share the same KMS customer-managed key to simplify key management while still providing encryption at rest. Versioning is enabled on all zones to support recovery from accidental overwrites. CloudWatch alarms cover Lambda error rates, Glue job failures, and S3 replication lag.

**Trade-offs**

Glue ETL on PySpark introduces a cold-start overhead (typically 1-3 minutes for DPU provisioning) that is acceptable for a batch pipeline running annually but would be unsuitable for near-real-time use cases. If TEA ever moves to more frequent data releases, Glue ETL would need to be replaced or supplemented with Glue Streaming or a lighter transformation mechanism.

**Risks and Mitigations**

- Orchestrator Lambda has a 15-minute execution limit. If Glue job startup is slow, the Lambda may time out before confirming job launch. Mitigation: Use asynchronous job submission (fire-and-forget StartJobRun) and rely on CloudWatch for job status monitoring rather than synchronous polling.
- Glue Crawler schema inference may mistype columns (e.g., FIPS codes inferred as integers). Mitigation: Define classifier overrides for known problematic columns in the Glue Catalog.

---

## Deployment Architecture

```mermaid
graph TB
    subgraph AWS_Account["AWS Account (Single Region - us-east-1)"]

        subgraph CFN_Root["CloudFormation Root Stack"]
            STK_STORAGE["Stack 1: Storage\n(S3 buckets, KMS, bucket policies,\nversioning, lifecycle rules)"]
            STK_IAM["Stack 2: IAM\n(Lambda roles, Glue roles,\nAthena role, GitHub OIDC role,\npermission boundaries)"]
            STK_PIPELINE["Stack 3: Pipeline\n(Lambda Extractor, Lambda Orchestrator,\nEventBridge cron rule,\nS3 EventBridge rule, SNS topic)"]
            STK_GLUE["Stack 4: Glue\n(Glue ETL Job 1, Glue ETL Job 2,\n3 Crawlers, Glue Database,\nGlue Catalog tables)"]
            STK_ATHENA["Stack 5: Athena\n(Athena Workgroup,\n4 Named Queries,\nquery result S3 prefix)"]
        end

        subgraph AZ_A["Availability Zone A (implicit)"]
            LAMBDA_A["Lambda: Extractor\nLambda: Orchestrator\n(multi-AZ by default)"]
        end

        subgraph AZ_B["Availability Zone B (implicit)"]
            LAMBDA_B["Lambda failover\n(AWS managed)"]
        end

        subgraph NoVPC["No VPC (Public AWS Endpoints)"]
            GLUE_COMPUTE["Glue ETL Workers\n(G.1X / Standard DPUs)\nEphemeral - no persistent ENI"]
            ATHENA_SVC["Athena Service\n(fully managed, no VPC placement)"]
            QS_SVC["QuickSight\n(fully managed, no VPC placement)"]
        end

        subgraph S3_LAYER["S3 (Regional - 11 9s durability)"]
            S3_RAW_D["Raw Zone Bucket\n(us-east-1, versioned, KMS)"]
            S3_PROC_D["Processed Zone Bucket\n(us-east-1, versioned, KMS)"]
            S3_CUR_D["Curated Zone Bucket\n(us-east-1, versioned, KMS)"]
            S3_ATHENA_D["Athena Results Bucket\n(us-east-1, KMS)"]
        end

        subgraph Monitoring["Observability (Regional)"]
            CW_D["CloudWatch\nLog Groups per Lambda + Glue\nMetric Alarms"]
            SNS_D["SNS Topic\n(email subscriptions)"]
        end

        subgraph KMS_LAYER["KMS (Regional)"]
            KMS_KEY["Customer Managed Key\nKey Policy scoped to\nLambda + Glue + Athena roles"]
        end
    end

    subgraph External_Deploy["External (Internet)"]
        GHA_D["GitHub Actions Runner\n(ubuntu-latest)\ncfn-lint → unit tests → cfn deploy"]
        TEA_D["TEA Website\ntea.texas.gov"]
    end

    STK_STORAGE -.->|creates| S3_RAW_D
    STK_STORAGE -.->|creates| S3_PROC_D
    STK_STORAGE -.->|creates| S3_CUR_D
    STK_STORAGE -.->|creates| S3_ATHENA_D
    STK_STORAGE -.->|creates| KMS_KEY

    STK_IAM -.->|creates roles consumed by| STK_PIPELINE
    STK_IAM -.->|creates roles consumed by| STK_GLUE
    STK_IAM -.->|creates roles consumed by| STK_ATHENA

    STK_PIPELINE -.->|creates| LAMBDA_A
    STK_GLUE -.->|creates| GLUE_COMPUTE
    STK_ATHENA -.->|creates| ATHENA_SVC

    GHA_D -->|OIDC → AssumeRole → cfn deploy| CFN_Root
    LAMBDA_A -->|HTTPS outbound| TEA_D
    LAMBDA_A -->|PutObject| S3_RAW_D
    GLUE_COMPUTE -->|reads/writes via VPC endpoint or public| S3_RAW_D
    GLUE_COMPUTE -->|writes| S3_PROC_D
    GLUE_COMPUTE -->|writes| S3_CUR_D
    ATHENA_SVC -->|scans| S3_CUR_D
    ATHENA_SVC -->|writes results| S3_ATHENA_D
    CW_D -->|alarm| SNS_D

    style NoVPC fill:#fff3cd,stroke:#856404
    style AZ_A fill:#d1ecf1,stroke:#0c5460
    style AZ_B fill:#d1ecf1,stroke:#0c5460
```

### Deployment Architecture Explanation

**Overview**

The deployment architecture reflects a single-region (us-east-1), single-account deployment with no VPC placement for any compute resources. This is a deliberate architectural choice aligned with the workload's public-data, read-only access pattern and the operational simplicity requirements of the platform.

**Key Components**

The five CloudFormation nested stacks are ordered by dependency: Storage and IAM are foundational and have no inter-stack dependencies. Pipeline depends on Storage (bucket ARNs) and IAM (role ARNs). Glue depends on Storage, IAM, and Pipeline (trigger integration). Athena depends on Storage and IAM. This ordering is enforced by CloudFormation `DependsOn` and cross-stack parameter exports.

**Relationships**

Stack outputs are passed as parameters to dependent stacks via CloudFormation exports. The IAM stack is a critical dependency — all execution roles are centrally defined and exported, ensuring that no stack creates its own ad-hoc roles that could bypass the permission boundary model.

**Design Decisions**

The decision to place all compute outside a VPC is appropriate for this workload. Lambda and Glue accessing S3 over public endpoints (or via S3 Gateway VPC Endpoints if added) eliminates the need to manage NAT Gateways, VPC peering, or private subnet routing — all of which add cost and operational complexity with no security benefit when the data source (TEA) is a public website and S3 is accessed via IAM-authenticated API calls. If this pipeline were to access an RDS database or private API in future phases, VPC placement should be reconsidered.

Lambda functions are inherently multi-AZ — AWS distributes Lambda execution environments across multiple availability zones within the region automatically. Glue ETL workers are also managed by AWS and distributed across AZs for the duration of a job run.

**NFR Considerations**

S3 provides 11 nines of data durability through cross-AZ replication within a region. No additional cross-region replication is currently configured, which is acceptable for a non-mission-critical analytics workload. For disaster recovery, the combination of S3 versioning and IaC (CloudFormation) means the full platform can be reconstructed in a secondary region if needed.

**Trade-offs**

Single-region deployment introduces a theoretical availability risk if us-east-1 experiences a region-wide outage. Given that this is an annual batch pipeline (not a real-time operational system), this risk is acceptable. A cross-region replication strategy for the curated S3 zone would be the first step toward multi-region resilience if requirements change.

**Risks and Mitigations**

- Stack deployment ordering errors could leave the platform in a partially deployed state. Mitigation: CloudFormation stack policies and rollback configurations ensure failed deployments revert to the last known good state.
- IAM stack changes (role ARN changes) cascade to all dependent stacks. Mitigation: IAM role ARNs are exported as stable CloudFormation exports; roles are not deleted and recreated on updates, only modified in place.

---

## Data Flow

```mermaid
flowchart TD
    A([TEA Website\ntea.texas.gov]) -->|Annual CSV/Excel download\nHTTPS GET| B

    subgraph Ingestion["Ingestion"]
        B[Lambda Extractor\nPython 3.12]
    end

    B -->|PutObject\nraw/tea_raw/{year}/{report_type}/| C

    subgraph RawZone["Raw Zone (S3)"]
        C[(Raw Bucket\nCSV / Excel\nKMS encrypted\nVersioned\nImmutable)]
    end

    C -->|S3 EventBridge\nPUT event| D

    subgraph Orchestration["Orchestration"]
        D[Lambda Orchestrator\nPython 3.12\nJob routing logic]
    end

    D -->|StartJobRun| E

    subgraph ETL1["ETL Job 1: raw → processed"]
        E[Glue PySpark Job\nSchema normalization\nType casting\nYear/report_type extraction\nNull handling]
    end

    E -->|WriteParquet\nprocessed/tea_cleaned/\nyear=X/report_type=Y/| F

    subgraph ProcessedZone["Processed Zone (S3)"]
        F[(Processed Bucket\nParquet\nHive-partitioned\nyear + report_type\nKMS encrypted)]
    end

    D -->|StartJobRun\n(after Job 1 completes)| G

    subgraph ETL2["ETL Job 2: processed → curated"]
        G[Glue PySpark Job\nMulti-year aggregation\nDemographic rollups\nDistrict/campus joins\nDelta calculations]
    end

    G -->|WriteParquet| H1
    G -->|WriteParquet| H2
    G -->|WriteParquet| H3

    subgraph CuratedZone["Curated Zone (S3)"]
        H1[(grad_rates_by_district\nParquet\nKMS)]
        H2[(grad_rates_trends\nParquet\nKMS)]
        H3[(grad_rates_demographic_summary\nParquet\nKMS)]
    end

    subgraph Catalog["Glue Data Catalog"]
        I[tx_graduation_rates_db\nTable schemas\nPartition metadata\nColumn statistics]
    end

    CR1[Crawler: Raw] -->|Schema discovery| C
    CR2[Crawler: Processed] -->|Schema + partition discovery| F
    CR3[Crawler: Curated] -->|Schema + partition discovery| H1 & H2 & H3
    CR1 & CR2 & CR3 -->|Register/update tables| I

    subgraph QueryLayer["Query Layer"]
        J[Amazon Athena\nWorkgroup\n4 Named Queries\nSQL on Parquet]
    end

    I -->|Table metadata| J
    H1 & H2 & H3 -->|S3 scan| J

    J -->|Query results\nCSV to S3| K[(Athena Results\nBucket)]

    subgraph Presentation["Presentation Layer"]
        L[QuickSight\nSPICE Datasets\n4 Dashboard Sheets]
    end

    K -->|SPICE import| L
    L -->|Interactive dashboards| M([Policy Analyst\nResearcher])

    subgraph Observability["Observability"]
        N[CloudWatch\nAlarms + Logs]
        O[SNS\nNotifications]
    end

    B & D & E & G -->|Metrics + Logs| N
    N -->|Alarm breach| O
    O -->|Email / ops alert| P([Administrator])

    style RawZone fill:#fff3cd,stroke:#856404
    style ProcessedZone fill:#cce5ff,stroke:#004085
    style CuratedZone fill:#d4edda,stroke:#155724
    style Presentation fill:#f8d7da,stroke:#721c24
```

### Data Flow Explanation

**Overview**

The data flow follows a strict left-to-right, zone-by-zone progression through the medallion architecture. Data quality and structure improve at each zone boundary: raw (original source fidelity) → processed (normalized, typed, partitioned) → curated (aggregated, analytics-ready). No component reads from a zone further right than its own outputs, preserving the unidirectional lineage.

**Key Components**

- Raw Zone: Stores source data exactly as received from TEA. Files are never modified after upload. KMS encryption and versioning ensure that the original data is always recoverable and auditable.
- Processed Zone: Hive-partitioned by year and report_type, enabling Athena and Glue to perform partition pruning and avoid full-table scans. Schema normalization at this stage handles multi-year inconsistencies in TEA's file formats.
- Curated Zone: Contains three purpose-built analytics tables. These tables are pre-aggregated for the most common query patterns, reducing Athena scan costs and improving QuickSight SPICE import speed.
- Glue Crawlers: Run after ETL jobs complete (or on a schedule) to update the Glue Data Catalog with new partitions, schema changes, and column statistics. Without crawler runs, Athena would not see newly written data.
- Athena Named Queries: Encode four key analytical access patterns — statewide trends over time, district-level comparison, demographic breakdown by subgroup, and year-over-year delta. These serve as both QuickSight data source queries and reusable analytics primitives for ad-hoc analysis.

**Relationships**

The Orchestrator Lambda is the sequencing control point between ETL Job 1 and ETL Job 2. In the current implementation, Job 2 is triggered after Job 1 — this sequential dependency must be explicitly managed. If Job 1 fails, Job 2 should not run. This logic resides in the Orchestrator Lambda code.

**Design Decisions**

Parquet was selected as the storage format for processed and curated zones because it is columnar (reducing Athena scan costs for analytical queries that select a subset of columns), supports efficient compression, and is natively supported by Glue PySpark, Athena, and QuickSight. CSV/Excel is retained only in the raw zone to preserve source fidelity.

Hive-style partitioning (year=2024/report_type=district/) enables Athena partition pruning — queries filtered by year or report_type scan only the relevant S3 prefixes, dramatically reducing cost and latency.

**NFR Considerations**

The data flow is designed for idempotency: if the Extractor runs twice for the same year, S3 versioning ensures the duplicate is stored but the ETL jobs can be written to check for existing output before re-processing. Athena queries are stateless and can be re-run at any time against the durable S3 datasets.

**Trade-offs**

The sequential ETL job chain (Job 1 → Job 2) increases total pipeline latency. If TEA releases data that requires immediate availability, the chain introduces a processing delay of potentially 10-30 minutes (Glue DPU warm-up + PySpark execution). For an annual batch process, this is immaterial.

**Risks and Mitigations**

- Glue Crawler run timing gaps: If the Orchestrator does not trigger crawler runs after ETL jobs, Athena will query stale partition metadata and miss newly written data. Mitigation: Trigger crawler runs from the Orchestrator Lambda after each Glue job completes, or configure crawlers to run on a schedule shortly after expected job completion windows.
- TEA file format changes between years: A new column, renamed header, or changed encoding in the source CSV will cause ETL Job 1 to fail or produce incorrect output. Mitigation: Schema validation step in ETL Job 1 with CloudWatch alarm on validation failures.

---

## Key Workflows

### Sequence Diagram 1: Annual Extraction Trigger Flow

```mermaid
sequenceDiagram
    participant EB as EventBridge<br/>(Annual Cron)
    participant EXT as Lambda Extractor<br/>(Python 3.12)
    participant TEA as TEA Website<br/>(tea.texas.gov)
    participant S3R as S3 Raw Zone
    participant CW as CloudWatch
    participant SNS as SNS Topic
    participant ADM as Administrator

    Note over EB: Annual cron fires<br/>(e.g., 0 8 * * 1 in September)
    EB->>EXT: Invoke (event payload: year, report_types)
    EXT->>CW: Log: extraction started, year=YYYY
    loop For each report_type (district, campus)
        EXT->>TEA: HTTPS GET /data/graduation-rates/{year}/{type}.csv
        TEA-->>EXT: 200 OK + file bytes (CSV/Excel)
        EXT->>S3R: PutObject raw/tea_raw/{year}/{type}/filename.csv<br/>+ metadata: source_url, fetch_timestamp, content_hash
        S3R-->>EXT: 200 OK + ETag
        EXT->>CW: Log: file uploaded, key=..., size=..., etag=...
    end
    EXT->>CW: Log: extraction complete, files=N, year=YYYY
    Note over EXT: Function returns success

    alt Extraction fails (HTTP error / timeout / S3 error)
        EXT->>CW: Log ERROR: extraction failed, reason=...
        CW->>CW: Lambda error metric increments
        CW-->>SNS: Alarm: LambdaExtractorErrorRate > 0
        SNS-->>ADM: Email: TEA extraction failure alert
    end
```

### Sequence Diagram 2: S3 Event → Glue ETL → Athena Ready Flow

```mermaid
sequenceDiagram
    participant S3R as S3 Raw Zone
    participant EB as EventBridge<br/>(S3 Rule)
    participant ORCH as Lambda Orchestrator<br/>(Python 3.12)
    participant G1 as Glue ETL Job 1<br/>(raw→processed)
    participant S3P as S3 Processed Zone
    participant G2 as Glue ETL Job 2<br/>(processed→curated)
    participant S3C as S3 Curated Zone
    participant CR as Glue Crawlers<br/>(processed + curated)
    participant CAT as Glue Data Catalog
    participant ATH as Athena
    participant CW as CloudWatch
    participant SNS as SNS Topic

    Note over S3R: New file PUT by Lambda Extractor
    S3R->>EB: S3 ObjectCreated event<br/>(bucket, key, size, etag)
    EB->>ORCH: Invoke with S3 event payload
    ORCH->>CW: Log: orchestration started, key=...
    ORCH->>ORCH: Parse year and report_type from S3 key
    ORCH->>G1: StartJobRun (year=YYYY, report_type=T,<br/>source_prefix=raw/tea_raw/YYYY/T/)
    G1->>S3R: Read raw CSV/Excel files
    G1->>G1: Normalize schema, cast types,<br/>handle nulls, add audit columns
    G1->>S3P: Write Parquet<br/>processed/tea_cleaned/year=YYYY/report_type=T/
    G1-->>CW: Job metrics (DPU-hours, rows written, errors)
    Note over G1: Job completes SUCCEEDED

    ORCH->>ORCH: Poll / wait for G1 completion<br/>(or use CloudWatch Events callback)
    ORCH->>G2: StartJobRun (year=YYYY,<br/>source_prefix=processed/tea_cleaned/)
    G2->>S3P: Read all years Parquet
    G2->>G2: Multi-year aggregation,<br/>demographic rollups, YOY delta calc
    G2->>S3C: Write 3 curated tables<br/>(by_district, trends, demographic_summary)
    G2-->>CW: Job metrics

    ORCH->>CR: StartCrawler (processed-crawler)
    ORCH->>CR: StartCrawler (curated-crawler)
    CR->>S3P: Discover partitions + schema
    CR->>S3C: Discover partitions + schema
    CR->>CAT: Update tx_graduation_rates_db tables
    CAT-->>ATH: Tables available for query

    Note over ATH: Analysts can now run named queries<br/>or QuickSight SPICE refresh

    alt Any Glue job fails
        G1-->>CW: Job state = FAILED
        CW->>SNS: Alarm: GlueJobFailure
        SNS-->>ADM: Alert: ETL job failure notification
        Note over ORCH: Orchestrator detects failure,<br/>does not proceed to next job
    end
```

### Key Workflows Explanation

**Overview**

The two sequence diagrams capture the two distinct trigger paths in the pipeline: the scheduled external ingestion path (annual cron → TEA fetch → raw S3) and the internal data processing path (S3 event → ETL chain → Athena availability). Together they cover the complete data journey from source to queryable state.

**Key Components**

- EventBridge Annual Cron: The sole external trigger for data ingestion. The cron schedule should be set to fire shortly after TEA's typical publication date for annual graduation rate reports (historically September/October). The event payload carries the target year and report type list, making the Lambda stateless.
- Lambda Orchestrator Polling: The Orchestrator must handle the asynchronous nature of Glue job execution. Options include: (1) synchronous polling with sleep loops (risky given Lambda 15-minute limit), (2) asynchronous fire-and-forget with a separate CloudWatch Events trigger on Glue job state change, or (3) Step Functions for durable orchestration (recommended Phase 2 enhancement).
- Glue Crawler Sequencing: Crawlers for the processed and curated zones must run after their respective ETL jobs complete. The Orchestrator triggers these crawler runs. Athena will return stale results if queries run before crawlers update the catalog.

**Relationships**

Sequence Diagram 1 ends when files land in the raw zone. Sequence Diagram 2 begins the moment those files trigger the S3 EventBridge rule. The handoff between the two sequences is the S3 PutObject event — this is the architectural coupling point between ingestion and processing.

**Design Decisions**

The decision to use Lambda for orchestration (rather than direct EventBridge → Glue integration) allows for pre-flight checks, conditional routing, and retry logic to be implemented in Python code. This flexibility is valuable for handling edge cases such as partial file uploads, duplicate year processing, or multi-file report types that require all files to arrive before ETL begins.

**NFR Considerations**

The error handling paths in both sequence diagrams terminate in SNS notifications to administrators. This ensures that failures are surfaced within minutes rather than discovered during the next analyst session. Lambda and Glue both emit detailed CloudWatch Logs that provide the diagnostic information needed for root cause analysis.

**Trade-offs**

The current Orchestrator polling design is the weakest point in the architecture. If Glue Job 1 takes longer than the Lambda timeout (15 minutes), the Orchestrator will fail and Job 2 will not be triggered. This is mitigated in Phase 2 by introducing Step Functions for durable, fault-tolerant job sequencing.

**Risks and Mitigations**

- Lambda Orchestrator timeout during long Glue jobs: Mitigation — switch to async Glue job submission and use a CloudWatch Events rule on Glue job state change to invoke a separate Lambda for job sequencing decisions.
- Duplicate S3 events (EventBridge can deliver events more than once): Mitigation — Orchestrator Lambda implements idempotency checks using the S3 ETag or a DynamoDB job-tracking table before submitting Glue jobs.

---

## Data Architecture (ERD)

```mermaid
erDiagram
    GRAD_RATES_BY_DISTRICT {
        string district_id PK "TEA district LEAID (7-digit)"
        string district_name "Official TEA district name"
        string county_name "Texas county name"
        string region_number "TEA education service center region (1-20)"
        int    report_year PK "Academic year (2020-2025)"
        string report_type "district | campus"
        float  overall_grad_rate "4-year cohort graduation rate (%)"
        float  african_american_grad_rate "Demographic subgroup rate"
        float  hispanic_grad_rate "Demographic subgroup rate"
        float  white_grad_rate "Demographic subgroup rate"
        float  econ_disadvantaged_grad_rate "Economic subgroup rate"
        float  special_education_grad_rate "Special ed subgroup rate"
        float  ell_grad_rate "English Language Learner rate"
        int    cohort_size "Total students in 4-year cohort"
        string masking_flag "TEA data suppression flag (<5 students)"
        timestamp etl_processed_at "ETL job execution timestamp"
        string source_file_key "S3 raw zone key of source file"
    }

    GRAD_RATES_TRENDS {
        string district_id PK "TEA district LEAID"
        int    report_year PK "Academic year"
        float  overall_grad_rate "Graduation rate for this year"
        float  yoy_delta "Year-over-year change in rate (pp)"
        float  three_year_avg "Rolling 3-year average rate"
        float  five_year_avg "Rolling 5-year average rate (where available)"
        float  state_avg_grad_rate "Statewide average for same year"
        float  delta_vs_state "District rate minus state average"
        string trend_direction "IMPROVING | DECLINING | STABLE"
        int    consecutive_years_declining "Count of consecutive decline years"
        timestamp etl_processed_at "ETL job execution timestamp"
    }

    GRAD_RATES_DEMOGRAPHIC_SUMMARY {
        string district_id PK "TEA district LEAID"
        int    report_year PK "Academic year"
        string demographic_group PK "Subgroup identifier"
        float  subgroup_grad_rate "Graduation rate for this subgroup"
        int    subgroup_cohort_size "Cohort size for subgroup"
        float  gap_vs_overall "Subgroup rate minus district overall rate"
        float  gap_vs_state_subgroup "Gap vs statewide average for same subgroup"
        string masking_flag "TEA suppression flag"
        timestamp etl_processed_at "ETL job execution timestamp"
    }

    GRAD_RATES_BY_DISTRICT ||--o{ GRAD_RATES_TRENDS : "district_id + report_year"
    GRAD_RATES_BY_DISTRICT ||--o{ GRAD_RATES_DEMOGRAPHIC_SUMMARY : "district_id + report_year"
    GRAD_RATES_TRENDS }o--|| GRAD_RATES_BY_DISTRICT : "references overall rate"
    GRAD_RATES_DEMOGRAPHIC_SUMMARY }o--|| GRAD_RATES_BY_DISTRICT : "references cohort + overall rate"
```

### Data Architecture Explanation

**Overview**

The three curated tables form a star-like schema optimized for the four Athena named query patterns. `grad_rates_by_district` acts as the fact table, containing all district-year combinations with full demographic breakdowns. `grad_rates_trends` is a pre-computed derived table that encodes temporal analysis (YOY delta, rolling averages, trend direction) to avoid repeating complex window function logic in every Athena query. `grad_rates_demographic_summary` normalizes the wide demographic columns of the fact table into a long/narrow format suitable for grouped demographic comparisons.

**Key Components**

- Composite Primary Keys: All three tables use composite PKs (district_id + report_year, with demographic_group added for the summary table) reflecting the natural grain of TEA graduation rate data — one record per district per year per demographic group.
- Masking Flag: TEA suppresses graduation rates for cohort sizes below 5 students to protect individual privacy. The masking_flag column preserves this suppression indicator rather than replacing suppressed values with NULL, which could be misinterpreted as missing data.
- ETL Audit Columns: `etl_processed_at` and `source_file_key` are added by Glue ETL Job 2 to every curated record, providing full lineage from dashboard value back to the specific raw S3 file that produced it.
- `delta_vs_state` and `gap_vs_state_subgroup`: These pre-computed comparison columns eliminate the need for self-joins against a state-level aggregate table in every Athena query, significantly reducing query complexity and cost.

**Relationships**

The ERD reflects a one-to-many relationship from the district-year fact to both derived tables. A single row in `grad_rates_by_district` (one district, one year) corresponds to multiple rows in `grad_rates_demographic_summary` (one row per demographic group). The trends table maintains a one-to-one relationship with the fact table on the district_id + report_year grain.

**Design Decisions**

The decision to pre-compute trend metrics (YOY delta, rolling averages, trend direction flags) in the curated layer rather than in Athena views is driven by three considerations: (1) it reduces Athena query cost by eliminating window functions on multi-year full-table scans, (2) it enables QuickSight to cache these metrics in SPICE without requiring complex calculated fields, and (3) it provides a stable, auditable definition of "trend direction" that is consistent across all consumers.

**NFR Considerations**

The long/narrow format of `grad_rates_demographic_summary` is more storage-efficient than wide format for sparse demographic data (TEA suppresses many demographic cells for small cohorts). Parquet columnar compression further reduces storage and scan costs for queries that only need a subset of demographic groups.

**Trade-offs**

Pre-computing trend metrics in the curated layer means that if the trend calculation logic changes (e.g., the definition of "STABLE" changes from ±0.5pp to ±1.0pp), the entire curated zone must be re-processed from the processed zone. This is acceptable given the annual batch cadence but would be a significant cost concern for higher-frequency pipelines.

**Risks and Mitigations**

- TEA changes district LEAID codes (e.g., district consolidation or renaming): The composite PK would break for historical joins. Mitigation: Add a `canonical_district_id` column and a district dimension table in Phase 2 to handle TEA entity changes over time.
- Masking flags not propagated correctly through ETL: Downstream consumers might treat suppressed values as legitimate zeros. Mitigation: Explicit data quality checks in ETL Job 2 that validate masking flag completeness and fail the job if suppression logic is violated.

---

## Security Architecture

```mermaid
graph TB
    subgraph Internet["Internet / Untrusted Zone"]
        TEA_S["TEA Website\ntea.texas.gov"]
        GHA_S["GitHub Actions Runner\nOIDC Token Issuer"]
        ANALYST_S["Policy Analyst\nBrowser"]
    end

    subgraph AWS_Boundary["AWS Account Boundary"]

        subgraph IAM_BOUNDARY["IAM Trust Boundary"]
            OIDC_PROV["IAM OIDC Identity Provider\ngithub.com/actions\nAudience: sts.amazonaws.com"]
            DEPLOY_ROLE["IAM Role: GitHub Deploy\nMax permissions: cfn:*, s3:GetObject (templates)\nNo data-plane access\nSession: 1 hour"]
        end

        subgraph DATA_PLANE["Data Plane IAM Roles"]
            LAMBDA_ROLE["IAM Role: Lambda Execution\nAllow: s3:PutObject (raw/*)\nAllow: s3:GetObject (raw/*)\nAllow: kms:GenerateDataKey\nAllow: kms:Decrypt\nAllow: logs:CreateLogGroup\nDeny: s3:* (processed/*, curated/*)"]
            ORCH_ROLE["IAM Role: Orchestrator Execution\nAllow: glue:StartJobRun\nAllow: glue:GetJobRun\nAllow: glue:StartCrawler\nAllow: s3:GetObject (raw/*)\nDeny: s3:PutObject (any)"]
            GLUE_ROLE["IAM Role: Glue ETL Execution\nAllow: s3:GetObject (raw/*, processed/*)\nAllow: s3:PutObject (processed/*, curated/*)\nAllow: kms:GenerateDataKey, kms:Decrypt\nAllow: glue:GetDatabase, glue:GetTable\nDeny: lambda:*, iam:*"]
            ATHENA_ROLE["IAM Role: Athena Query\nAllow: s3:GetObject (curated/*)\nAllow: s3:PutObject (athena-results/*)\nAllow: glue:GetTable, glue:GetDatabase\nAllow: kms:Decrypt\nDeny: s3:* (raw/*, processed/*)"]
        end

        subgraph ENCRYPTION["Encryption Layer"]
            KMS_S["KMS Customer Managed Key\nKey Policy:\n- Lambda role: GenerateDataKey + Decrypt\n- Glue role: GenerateDataKey + Decrypt\n- Athena role: Decrypt\n- Deploy role: DescribeKey only\nKey rotation: annual (AWS managed)"]
        end

        subgraph S3_BUCKETS["S3 Bucket Policies"]
            RAW_BUCKET["Raw Bucket Policy\nAllow PutObject: Lambda role only\nAllow GetObject: Lambda + Glue roles\nDeny: PublicAccess (BlockPublicAcls)\nDeny: non-HTTPS requests (aws:SecureTransport)\nDeny: non-KMS uploads (s3:x-amz-server-side-encryption)"]
            PROC_BUCKET["Processed Bucket Policy\nAllow PutObject: Glue role only\nAllow GetObject: Glue role only\nDeny: PublicAccess\nDeny: non-HTTPS\nDeny: non-KMS"]
            CUR_BUCKET["Curated Bucket Policy\nAllow PutObject: Glue role only\nAllow GetObject: Glue + Athena roles\nDeny: PublicAccess\nDeny: non-HTTPS\nDeny: non-KMS"]
        end

        subgraph QS_ACCESS["QuickSight Access Boundary"]
            QS_ROLE["QuickSight Service Role\nAllow: athena:StartQueryExecution\nAllow: athena:GetQueryResults\nAllow: s3:GetObject (athena-results/*)\nAllow: s3:GetObject (curated/*)\nScoped to specific Athena workgroup"]
        end

        subgraph MONITORING_SEC["Security Monitoring"]
            CW_SEC["CloudWatch\nCloudTrail API audit logs\nLambda error alarms\nGlue failure alarms\nUnauthorized API call metric filter"]
            SNS_SEC["SNS Security Alerts"]
        end
    end

    GHA_S -->|OIDC JWT token| OIDC_PROV
    OIDC_PROV -->|AssumeRoleWithWebIdentity| DEPLOY_ROLE
    DEPLOY_ROLE -->|cfn:CreateStack/UpdateStack| AWS_Boundary

    LAMBDA_ROLE -->|KMS encrypt on upload| KMS_S
    GLUE_ROLE -->|KMS encrypt/decrypt| KMS_S
    ATHENA_ROLE -->|KMS decrypt| KMS_S

    LAMBDA_ROLE -.->|scoped to| RAW_BUCKET
    ORCH_ROLE -.->|read-only| RAW_BUCKET
    GLUE_ROLE -.->|read/write scoped| PROC_BUCKET
    GLUE_ROLE -.->|write scoped| CUR_BUCKET
    ATHENA_ROLE -.->|read only| CUR_BUCKET

    ANALYST_S -->|HTTPS + QuickSight auth| QS_ROLE

    CW_SEC -->|alarm| SNS_SEC

    style Internet fill:#f8d7da,stroke:#721c24
    style IAM_BOUNDARY fill:#d1ecf1,stroke:#0c5460
    style ENCRYPTION fill:#fff3cd,stroke:#856404
    style S3_BUCKETS fill:#d4edda,stroke:#155724
```

### Security Architecture Explanation

**Overview**

The security architecture applies a defense-in-depth model with four distinct control layers: identity/authentication (IAM roles, OIDC), authorization (scoped role policies, S3 bucket policies), encryption (KMS CMK for all data at rest, HTTPS for all data in transit), and monitoring (CloudTrail, CloudWatch metric filters, SNS alerts). No component has broader permissions than required for its specific function.

**Key Components**

- OIDC Identity Provider: Eliminates static AWS access keys from GitHub Actions entirely. The OIDC trust relationship is scoped to the specific GitHub repository and branch (e.g., `repo:org/repo:ref:refs/heads/main`), preventing other repositories or branches from assuming the deploy role.
- Lambda Extraction Role vs. Orchestrator Role: These are deliberately separate IAM roles despite both being Lambda functions. The Extractor needs S3 write access to the raw zone; the Orchestrator needs Glue job invocation rights but no S3 write access. Combining them would violate least-privilege.
- Glue ETL Role: The broadest data-plane role, as Glue needs to read from one zone and write to another. The policy scope is limited to specific S3 prefixes using conditions (aws:RequestedRegion, s3:prefix) to prevent any Glue job from writing to the raw zone.
- KMS Key Policy: The key policy is the ultimate authorization backstop for encryption operations. Even if an IAM role policy is misconfigured to allow S3 access, the KMS key policy independently enforces which principals can perform crypto operations on the encrypted data.
- S3 Bucket Policies: The `aws:SecureTransport` condition denies all non-HTTPS requests at the bucket policy level, regardless of IAM role. The `s3:x-amz-server-side-encryption` condition ensures all uploads must specify KMS encryption, preventing accidental unencrypted uploads.

**Relationships**

The security controls form concentric rings: IAM policies (first ring) → S3 bucket policies (second ring) → KMS key policy (third ring). All three must permit an operation for it to succeed. This multi-layer model ensures that a misconfiguration in any single layer does not result in a security breach.

**Design Decisions**

The decision not to place Lambda or Glue in a VPC is a conscious trade-off. VPC placement for these services adds NAT Gateway costs and routing complexity without materially improving the security posture for this workload. Data-in-transit protection is achieved via HTTPS (Lambda to S3) and AWS internal encryption (Glue to S3 within the AWS network). If the pipeline were to access private RDS or internal APIs, VPC placement would become mandatory.

No VPC endpoints (S3 Gateway or Interface) are currently configured. Adding an S3 Gateway VPC Endpoint in a future phase would allow Glue (if placed in a VPC) to access S3 without traversing the public internet, further tightening the network boundary.

**NFR Considerations**

Annual KMS key rotation is enabled, ensuring that data encrypted with the current key version remains decryptable while new data uses a fresh data encryption key. CloudTrail logs all API calls to S3, KMS, Glue, Lambda, and IAM — providing a complete audit trail for compliance and forensic investigation.

**Trade-offs**

Using a single KMS CMK across all three S3 zones simplifies key management but means that a compromised key grants access to all zones. A more secure (but more operationally complex) model would use separate CMKs per zone with separate key policies, so that the Extractor Lambda role's key access cannot be used to decrypt processed or curated data.

**Risks and Mitigations**

- OIDC misconfiguration (overly broad subject claim) could allow any branch or repository to assume the deploy role. Mitigation: Restrict the IAM role trust policy condition to `token.actions.githubusercontent.com:sub` with an exact match on the repository and branch.
- KMS key deletion is irreversible after the 7-30 day waiting period. Mitigation: Enable KMS key deletion protection via a key policy Deny on `kms:ScheduleKeyDeletion` for all principals except a dedicated break-glass admin role.
- S3 bucket policy drift (manual console changes bypassing IaC). Mitigation: Enable AWS Config rule `s3-bucket-policy-not-more-permissive` and alert on deviations from the CloudFormation-defined policy.

---

## Phased Development

### Phase 1: MVP (Current State)

```mermaid
graph LR
    subgraph Phase1["Phase 1: MVP (Built)"]
        direction LR
        A[EventBridge\nAnnual Cron] --> B[Lambda\nExtractor]
        B --> C[(S3 Raw)]
        C --> D[EventBridge\nS3 Rule]
        D --> E[Lambda\nOrchestrator]
        E --> F[Glue ETL\nJob 1]
        F --> G[(S3 Processed)]
        E --> H[Glue ETL\nJob 2]
        H --> I[(S3 Curated)]
        G & I --> J[Glue Crawlers\nx3]
        J --> K[Glue Data\nCatalog]
        K --> L[Athena\nWorkgroup]
        L --> M[QuickSight\nSPICE]
        N[CloudWatch\n+ SNS] -.->|monitors| B & E & F & H
        O[CloudFormation\n5 Stacks] -.->|manages| A & B & C & F & H & K & L
        P[GitHub Actions\nCI/CD] -.->|deploys| O
    end

    style Phase1 fill:#d4edda,stroke:#155724
```

**Phase 1 Capabilities:**
- Annual TEA data ingestion via scheduled Lambda
- Schema normalization and multi-year aggregation via Glue PySpark
- SQL analytics via Athena with 4 named queries
- Interactive dashboards via QuickSight SPICE
- Full IaC via CloudFormation with GitHub Actions CI/CD
- Basic monitoring via CloudWatch + SNS

### Phase 2: Enhanced Architecture (Recommendations)

```mermaid
graph TB
    subgraph Phase2["Phase 2: Enhanced"]

        subgraph Ingestion2["Enhanced Ingestion"]
            EB2[EventBridge\nCron] --> SF_EXT[Step Functions\nExtraction Workflow]
            SF_EXT --> LB2[Lambda\nExtractor v2\n+ retry logic]
            SF_EXT --> LB_VAL[Lambda\nSchema Validator\nnew in Phase 2]
            LB2 --> S3R2[(S3 Raw)]
            LB_VAL -->|fail fast| SNS2[SNS Alerts]
        end

        subgraph Orchestration2["Durable Orchestration"]
            S3R2 --> EB_S32[EventBridge\nS3 Rule]
            EB_S32 --> SF_ETL[Step Functions\nETL Workflow\nnew in Phase 2]
            SF_ETL --> DQ[AWS Glue\nData Quality\nnew in Phase 2]
            DQ -->|pass| G1_2[Glue ETL Job 1\nraw→processed]
            DQ -->|fail| SNS2
            G1_2 --> S3P2[(S3 Processed)]
            S3P2 --> G2_2[Glue ETL Job 2\nprocessed→curated]
            G2_2 --> S3C2[(S3 Curated)]
        end

        subgraph Analytics2["Enhanced Analytics"]
            S3C2 --> CR2[Glue Crawlers]
            CR2 --> CAT2[Glue Data Catalog]
            CAT2 --> ATH2[Athena\nWorkgroup]
            ATH2 --> QS2[QuickSight\nSPICE + Row-Level Security\nnew in Phase 2]
            S3C2 --> RS[Redshift Serverless\nnew in Phase 2\nfor heavy ad-hoc analytics]
            RS --> QS2
        end

        subgraph DataQuality2["Data Lineage + Quality"]
            LF[AWS Lake Formation\nnew in Phase 2\nColumn-level security\nData lineage] -.->|governs| S3R2 & S3P2 & S3C2
        end

        subgraph Monitoring2["Enhanced Monitoring"]
            CW2[CloudWatch\nDashboard] --> SNS2
            SF_ETL & SF_EXT -->|execution metrics| CW2
            DQ -->|quality scores| CW2
        end
    end

    style Phase2 fill:#cce5ff,stroke:#004085
```

**Phase 2 Additions:**

| Enhancement | Justification |
|---|---|
| AWS Step Functions for orchestration | Replaces Lambda polling with durable, visual, retryable state machines — eliminates Lambda timeout risk for long Glue jobs |
| AWS Glue Data Quality | Automated row-count checks, null rate validation, and schema conformance before data advances to the next zone |
| Lambda Schema Validator | Pre-flight check on raw TEA files before ETL begins — catches format changes early and prevents corrupt data from entering the lake |
| AWS Lake Formation | Column-level access control (e.g., restrict access to demographic subgroup data by role) and automated data lineage tracking |
| Redshift Serverless | Optional addition for power users requiring complex multi-table joins or ML feature engineering that exceeds Athena's ad-hoc query sweet spot |
| QuickSight Row-Level Security | Allows future scenarios where district administrators can only see their own district's data |
| CloudWatch Dashboard | Centralized operational visibility for the full pipeline with custom metrics from Step Functions executions |

### Migration Path

**Phase 1 → Phase 2 Migration Strategy:**

1. **Step Functions Introduction (Low Risk):** The Lambda Orchestrator can be replaced by a Step Functions state machine without any changes to Glue jobs, S3 structure, or Athena. The EventBridge S3 rule target changes from Lambda to Step Functions. The existing Lambda Orchestrator code becomes the error-handling branch. Deploy via a new CloudFormation stack (Stack 6: Orchestration) and update Stack 3 (Pipeline) to point to Step Functions.

2. **Glue Data Quality Addition (Zero Downtime):** Glue Data Quality rules are added as a new step in the Glue ETL job scripts (or as a separate Glue job triggered before the existing jobs). No schema or S3 structure changes required. A failed quality check halts the pipeline and fires an SNS alert rather than advancing bad data.

3. **Lake Formation Adoption (Requires IAM Migration):** This is the most disruptive change. Adding Lake Formation as a governance layer requires migrating all S3 bucket permissions from IAM/bucket policies to Lake Formation grants. A parallel-run period (both IAM and Lake Formation permissions active) is recommended before full cutover.

4. **Redshift Serverless (Additive):** Redshift Serverless can be added alongside Athena without any changes to the existing pipeline. A new Glue job copies curated Parquet data to Redshift on the same schedule. This is an opt-in capability for power analytics users.

5. **Schema Validator Lambda (Additive):** Deployed as a new Lambda triggered by the same S3 EventBridge rule as the Orchestrator, running before the Orchestrator. If validation fails, the Orchestrator is not invoked. No changes to existing components.

---

## Non-Functional Requirements Analysis

### Scalability

**Current State Assessment:**
The pipeline is designed for a workload of approximately 1,200 Texas school districts and 9,000 campuses across 6 years (2020-2025), producing annual files on the order of tens of megabytes. All compute components are serverless and scale automatically.

**Scalability Dimensions:**

| Dimension | Current Design | Scaling Limit | Mitigation if Exceeded |
|---|---|---|---|
| Data Volume per Year | ~50-100 MB CSV/Excel | Glue handles TB-scale PySpark | No action needed for current TEA volumes |
| Number of Years | 6 years (2020-2025) | S3: unlimited; Athena: partition pruning handles 100s of partitions | Add partition projection if partitions exceed 10,000 |
| Concurrent Glue Jobs | 2 sequential jobs per run | Glue concurrent job limit (default 50) | No issue for single annual run |
| Athena Query Concurrency | Named queries + ad-hoc | Athena default: 20 concurrent queries per workgroup | Set workgroup per-query data limit; add workgroup isolation per user group |
| QuickSight SPICE Capacity | Pre-imported datasets | SPICE capacity scales with subscription tier | Monitor SPICE utilization; increase capacity as needed |
| Lambda Concurrency | 2 Lambdas, triggered once annually | 1,000 concurrent executions (default) | No issue; reserve 10 concurrent executions per Lambda |

**Horizontal Scalability:** The S3 + Parquet + Athena architecture scales horizontally by design. Adding new report types (e.g., chronic absenteeism, assessment scores) only requires new S3 prefixes and Glue job configurations — no schema migrations or capacity planning.

**Vertical Scalability:** Glue ETL job DPU count is configurable per job. If TEA releases significantly larger datasets, increasing the DPU count in the CloudFormation parameter is the only change required.

### Performance

**Latency Requirements:**

| Operation | Current Performance | Target | Notes |
|---|---|---|---|
| Annual extraction (Lambda) | ~30-60 seconds per file | <5 minutes total | Acceptable; TEA files are small |
| Glue ETL Job 1 | ~5-15 minutes (G.1X DPUs) | <30 minutes | DPU warm-up dominates; PySpark execution is fast for MB-scale data |
| Glue ETL Job 2 | ~10-20 minutes | <30 minutes | Multi-year aggregation is the most compute-intensive step |
| Athena named query | ~3-10 seconds (partitioned Parquet) | <30 seconds | Parquet + partitioning provides excellent Athena performance |
| QuickSight dashboard load | <1 second (SPICE cached) | <2 seconds | SPICE eliminates Athena scan latency for dashboard views |
| End-to-end pipeline | ~30-45 minutes after cron fires | <2 hours | Annual batch; latency is not time-critical |

**Performance Optimizations in Place:**
- Parquet columnar format reduces Athena bytes scanned by 60-80% compared to CSV for analytical queries
- Hive-style partitioning (year=, report_type=) enables Athena partition pruning, eliminating irrelevant S3 file scans
- SPICE caching in QuickSight pre-computes and stores aggregated dashboard data, eliminating Athena re-scan on every user interaction
- Three pre-aggregated curated tables reduce Athena query complexity vs. deriving all metrics from raw data

**Phase 2 Performance Improvements:**
- Glue Data Quality checks can add ~2-5 minutes but are offset by preventing expensive re-runs caused by bad data
- Redshift Serverless provides sub-second SQL response for complex ad-hoc queries that exceed Athena's sweet spot

### Security

**Security Controls Summary:**

| Control Category | Implementation | Standard Alignment |
|---|---|---|
| Authentication | IAM roles + OIDC federation | AWS IAM best practices, no long-lived keys |
| Authorization | Least-privilege IAM policies + S3 bucket policies | AWS Security Pillar (WAF) |
| Encryption at Rest | KMS CMK on all S3 zones + Glue temp storage | NIST 800-53 SC-28 |
| Encryption in Transit | HTTPS enforced via S3 bucket policy condition | NIST 800-53 SC-8 |
| Audit Logging | CloudTrail + CloudWatch Logs for all API calls | NIST 800-53 AU-2, AU-3 |
| Secrets Management | No application secrets (public TEA URL, IAM roles) | N/A — no credentials in code |
| Vulnerability Management | GitHub Actions cfn-lint + unit tests pre-deploy | DevSecOps pipeline integration |
| Data Classification | Public data (TEA publishes openly); no PII except masking flags | Low sensitivity — public education data |

**Security Gaps and Roadmap:**
- No AWS Config rules currently defined for drift detection (Phase 2: add Config conformance pack)
- No GuardDuty enabled for threat detection (Phase 2: enable GuardDuty on account)
- No VPC endpoints for S3 (acceptable for current architecture; add if VPC is introduced in Phase 2)

### Reliability

**Reliability Design:**

| Component | Failure Mode | Recovery Mechanism | RTO | RPO |
|---|---|---|---|---|
| Lambda Extractor | Function error / TEA timeout | CloudWatch alarm → SNS → manual re-trigger | Hours (manual) | 0 (no data loss — re-run fetches same TEA file) |
| Lambda Orchestrator | Function error / Glue API error | CloudWatch alarm → SNS; re-trigger via S3 event replay | Hours (manual) | 0 |
| Glue ETL Job | Job failure / DPU error | CloudWatch alarm → SNS; re-trigger from Orchestrator | Hours (manual) | 0 (idempotent re-run) |
| S3 Data Lake | Accidental file deletion | S3 versioning → restore previous version | Minutes (self-service) | Near-zero (version preserved) |
| Athena | Service outage (AWS-managed) | AWS SLA 99.9%; no action required | Per AWS SLA | 0 (queries re-run against S3) |
| QuickSight | SPICE refresh failure | Manual SPICE refresh trigger; alert on failure | Hours (manual) | 0 (underlying data intact) |
| CloudFormation stacks | Stack drift / partial failure | CFN rollback to last successful state; re-deploy from GitHub | Hours | 0 (IaC is source of truth) |

**Multi-AZ Considerations:**
Lambda and Glue are AWS-managed multi-AZ services — individual AZ failures do not impact execution. S3 provides cross-AZ durability within the region. The pipeline has no single points of failure at the AZ level.

**Backup and Recovery:**
S3 versioning on all zones provides point-in-time recovery for any data object. CloudFormation template source in GitHub provides infrastructure recovery capability. Raw zone immutability ensures that processed and curated data can always be re-derived.

### Maintainability

**Maintainability Design Principles:**

| Principle | Implementation |
|---|---|
| Infrastructure as Code | 100% CloudFormation — no manual console resources |
| Modular Stack Design | 5 nested stacks allow independent updates (e.g., update Glue scripts without touching IAM) |
| CI/CD Pipeline | GitHub Actions with cfn-lint, unit tests, and staged deploy — prevents untested changes from reaching production |
| Separation of Concerns | Each Lambda function has a single responsibility (extract vs. orchestrate) |
| Parameterized Configuration | Year, report_type lists, and S3 prefixes are CloudFormation parameters — no hardcoded values in code |
| Observability | CloudWatch Logs + Metrics provide sufficient visibility for annual operational cadence |
| Documentation | Architectural diagrams + IaC serve as living documentation of the system state |

**Operational Runbook Requirements (Phase 2):**
- Annual trigger verification checklist (confirm EventBridge cron fires, Lambda succeeds, files arrive in raw zone)
- ETL job monitoring guide (how to interpret Glue job metrics, when to increase DPUs)
- TEA website change detection process (what to do when Lambda extraction fails due to URL or format change)
- QuickSight SPICE refresh troubleshooting guide

---

## Risks and Mitigations

| # | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| 1 | **TEA Website Structure Change:** TEA redesigns tea.texas.gov, changes file download URLs, or modifies CSV/Excel column headers between annual releases. Lambda Extractor fails or Glue ETL Job 1 produces incorrect output with no immediate alert. | Medium (TEA has historically changed report formats between years) | High (pipeline fails silently; stale dashboard data presented to analysts) | (1) CloudWatch alarm on Lambda HTTP non-200 responses. (2) Schema validation Lambda (Phase 2) that compares incoming file headers against expected schema and fires SNS alert on mismatch before ETL runs. (3) Maintain a schema change log for TEA file formats by year. |
| 2 | **Lambda Orchestrator Timeout During Glue Job Polling:** If the Orchestrator polls synchronously for Glue job completion, it will hit the 15-minute Lambda timeout for longer-running jobs, leaving Job 2 untriggered. | Medium (Glue DPU warm-up + PySpark execution can approach 15 minutes) | High (curated zone not updated; Athena queries return prior-year data) | (1) Switch to asynchronous Glue job submission (fire-and-forget) immediately. (2) Use a CloudWatch Events rule on Glue job state change (`JobRunState: SUCCEEDED`) to invoke a second Lambda that triggers Job 2. (3) Phase 2: Replace with Step Functions for durable, timeout-free orchestration. |
| 3 | **TEA Data Suppression Masking Flag Propagation Failure:** ETL jobs incorrectly handle TEA's data masking (cells suppressed for cohorts <5 students), resulting in suppressed values being treated as zeros or nulls. Dashboard shows incorrect graduation rates for small districts or demographic subgroups. | Low-Medium (requires specific ETL logic error) | High (data accuracy violation; could mislead policy decisions affecting small communities) | (1) Explicit Glue Data Quality rule (Phase 2) validating that masking_flag is non-null wherever the source cell was suppressed. (2) Unit tests in GitHub Actions that test ETL transformation logic against a synthetic dataset containing masked values. (3) QuickSight calculated field that displays "Data Suppressed" instead of a rate value when masking_flag is set. |
| 4 | **EventBridge Duplicate S3 Event Delivery:** EventBridge guarantees at-least-once delivery. A duplicate S3 ObjectCreated event could trigger two concurrent runs of the Orchestrator, launching duplicate Glue jobs that produce duplicate or corrupted output in the processed/curated zones. | Low (duplicate delivery is rare but possible during AWS service events) | Medium (duplicate Parquet files in processed/curated zones; potential double-counting in aggregations) | (1) Orchestrator Lambda implements idempotency check: before launching Glue jobs, query Glue job history to confirm no running/succeeded job exists for the same S3 key. (2) Glue ETL jobs use overwrite mode for output partitions (`mode=overwrite`) — duplicate runs produce identical output rather than appending duplicates. (3) Phase 2: DynamoDB idempotency table keyed on S3 ETag + event timestamp. |
| 5 | **CloudFormation Nested Stack Cross-Dependency Failure During Updates:** Updating a foundational stack (Storage or IAM) that exports ARNs consumed by Pipeline, Glue, or Athena stacks can fail mid-update if exported values change. This can leave the platform in a partially updated, inconsistent state. | Low-Medium (occurs when IAM role ARNs or S3 bucket ARNs change) | High (pipeline inoperable until stack state is manually reconciled) | (1) Use immutable resource naming conventions (bucket names, role names) in CloudFormation to prevent ARN changes on updates. (2) Enable CloudFormation stack termination protection on all production stacks. (3) GitHub Actions workflow runs cfn-lint and validates change sets before executing updates. (4) Test stack updates in a staging environment before production. |
| 6 | **QuickSight SPICE Dataset Staleness:** QuickSight SPICE datasets are not automatically refreshed when new curated Parquet data is written to S3. If the SPICE refresh is not triggered after ETL completes, analysts view prior-year data on dashboards without any staleness indicator. | High (SPICE refresh must be explicitly triggered or scheduled; it does not respond to S3 events) | Medium (analysts make decisions on stale data; loss of trust in dashboard accuracy) | (1) Trigger QuickSight SPICE dataset refresh via the QuickSight API from the Orchestrator Lambda after Glue crawlers complete. (2) Add a "Data Last Refreshed: [timestamp]" calculated field to every QuickSight dashboard sheet sourced from the ETL audit column `etl_processed_at`. (3) CloudWatch alarm on QuickSight dataset refresh failure (via CloudWatch Events integration with QuickSight). |
| 7 | **KMS Key Accidental Deletion or Disablement:** If the KMS CMK is accidentally disabled or scheduled for deletion, all S3 read/write operations across all three zones will fail immediately, rendering the pipeline and all historical data inaccessible. | Very Low (requires deliberate IAM action) | Critical (complete platform outage; all data encrypted and unreadable) | (1) KMS key policy includes an explicit Deny on `kms:DisableKey` and `kms:ScheduleKeyDeletion` for all principals except a dedicated break-glass admin role. (2) CloudWatch alarm on KMS key state change (`aws.kms` CloudTrail events for DisableKey/ScheduleKeyDeletion). (3) AWS Config rule `cmk-backing-key-rotation-enabled` monitors key health. |
| 8 | **TEA Annual Report Publication Delay:** TEA delays publishing annual graduation rate data beyond the EventBridge cron schedule date. Lambda Extractor fires, fetches a prior-year file or receives a 404, and either silently succeeds (overwriting nothing) or fails and triggers false alerts. | Medium (TEA publication dates vary year to year) | Low-Medium (unnecessary alert noise; no data loss) | (1) Lambda Extractor includes content-hash comparison against the most recently uploaded raw file — if the hash matches, the run is logged as "no new data" rather than an error. (2) Parameterize the EventBridge cron to be easily adjustable via CloudFormation parameter update. (3) Implement a separate "expected data by date" alarm that fires in November if no new raw file has arrived since August — a proactive check that TEA published on schedule. |

---

## Technology Stack Recommendations

### Current Stack Assessment

| Layer | Technology | Assessment | Recommendation |
|---|---|---|---|
| Ingestion | AWS Lambda (Python 3.12) | Correct choice. Lightweight, cost-efficient for annual HTTP fetch. | Maintain. Add retry logic with exponential backoff for TEA HTTP timeouts. |
| Orchestration | AWS Lambda (Python 3.12) | Functional but fragile (15-min timeout, no visual state). | Phase 2: Replace with AWS Step Functions Express Workflows for durable sequencing. |
| ETL | AWS Glue PySpark | Appropriate for multi-year aggregation logic. Slightly over-engineered for current data volumes (MB scale). | Maintain for current volumes. If data stays under 1 GB/year, consider AWS Glue Python Shell jobs (cheaper, faster startup) for schema normalization. |
| Storage | Amazon S3 + KMS | Ideal choice. 11 nines durability, infinite scale, cost-efficient, native Parquet support. | Maintain. Add S3 Intelligent-Tiering lifecycle policy for raw zone files older than 1 year (cost optimization). |
| Catalog | AWS Glue Data Catalog | Correct choice. Native integration with Athena, Glue, and QuickSight. | Phase 2: Migrate to AWS Lake Formation for column-level security and data lineage. |
| Query | Amazon Athena (v3) | Ideal for ad-hoc SQL on S3 Parquet with low query frequency. Cost-efficient (pay per TB scanned). | Maintain. Enable Athena query result reuse (24-hour cache) for repeated named queries. |
| Visualization | Amazon QuickSight (SPICE) | Good choice for managed BI with AWS native integration. SPICE provides fast dashboard response. | Maintain. Phase 2: Enable Row-Level Security for district-specific views. |
| IaC | AWS CloudFormation (nested stacks) | Correct choice for AWS-native IaC. 5-stack modular design is well-structured. | Maintain. Consider AWS CDK in Phase 3 for higher-level abstractions and stronger type safety. |
| CI/CD | GitHub Actions + OIDC | Industry best practice. OIDC eliminates static credentials risk. | Maintain. Add integration test stage that validates Athena named queries post-deploy. |
| Monitoring | CloudWatch + SNS | Sufficient for current operational cadence. | Phase 2: Add CloudWatch Dashboard for visual pipeline health. Add PagerDuty/Slack integration via SNS for faster operator notification. |
| Data Format | Parquet (processed + curated) | Correct choice for columnar analytics workloads. | Maintain. Consider enabling Parquet ZSTD compression (better ratio than Snappy for text-heavy TEA data). |

### Phase 2 Technology Additions

| Technology | Purpose | Justification |
|---|---|---|
| AWS Step Functions | Replace Lambda Orchestrator | Durable, visual, retryable workflow — eliminates timeout risk and simplifies error handling |
| AWS Glue Data Quality | Automated data validation | Catch TEA format changes and data anomalies before they propagate to curated zone |
| AWS Lake Formation | Data governance | Column-level security, automated lineage tracking, centralized access control |
| Redshift Serverless | Heavy ad-hoc analytics | Complements Athena for analysts requiring complex multi-table joins or ML feature prep |
| AWS Config | Drift detection | Detect and alert on unauthorized changes to S3 bucket policies, KMS key policies, or IAM roles |
| AWS GuardDuty | Threat detection | Anomalous S3 access patterns (e.g., bulk download of curated data by unexpected principal) |

---

## Next Steps

### Immediate (Within Current Sprint)

1. **Async Glue Job Submission:** Modify the Lambda Orchestrator to use asynchronous Glue job submission with a CloudWatch Events rule on Glue job state change (`JobRunState: SUCCEEDED/FAILED`) rather than synchronous polling. This eliminates the Lambda timeout risk and is a zero-dependency code change.

2. **SPICE Auto-Refresh:** Implement QuickSight SPICE dataset refresh API call from the Orchestrator Lambda after Glue Crawlers complete. Add `etl_processed_at` display to all QuickSight dashboard sheets so analysts can self-verify data freshness.

3. **Idempotency for Duplicate Events:** Add an S3 ETag check in the Orchestrator Lambda before submitting Glue jobs. Compare the incoming S3 event ETag against the ETag of the last successfully processed file for the same year/report_type prefix. Skip submission if they match.

4. **TEA Schema Change Detection:** Add a simple column-header validation step at the top of Glue ETL Job 1 that compares incoming CSV headers against an expected schema definition stored as a CloudFormation parameter or S3 config file. Fail fast and fire SNS alert if unexpected headers are detected.

5. **KMS Key Policy Hardening:** Add explicit Deny statements to the KMS key policy for `kms:DisableKey` and `kms:ScheduleKeyDeletion` for all principals except the account root. Enable a CloudWatch alarm on these KMS API calls via CloudTrail metric filter.

### Short-Term (Phase 2 — Next Quarter)

6. **Step Functions Orchestration:** Introduce an AWS Step Functions state machine to replace the Lambda Orchestrator. Define states for: validate raw file → trigger Job 1 → wait for Job 1 → trigger Job 2 → wait for Job 2 → trigger crawlers → refresh SPICE → notify success/failure. This eliminates all Lambda timeout risks and provides a visual execution history.

7. **Glue Data Quality Rules:** Define Glue Data Quality ruleset for the processed zone (minimum row count per year, null rate thresholds for key columns, valid range checks for graduation rates 0-100). Integrate as a pre-condition step before ETL Job 2 runs.

8. **CloudWatch Operations Dashboard:** Build a CloudWatch Dashboard covering: Lambda invocation count + error rate, Glue job run duration + DPU usage, Athena query count + bytes scanned, S3 object count per zone, KMS API call volume. This provides at-a-glance pipeline health for the administrator.

9. **Staging Environment:** Add a second CloudFormation deployment target (staging account or staging prefix) in GitHub Actions. Deploy to staging on pull request merge, deploy to production only on tagged release. This allows safe testing of TEA schema changes and Glue job updates.

10. **S3 Intelligent-Tiering Lifecycle Policy:** Add an S3 Intelligent-Tiering lifecycle rule on the raw zone for objects older than 365 days. TEA raw files from 2020-2023 will never be modified again — moving them to Intelligent-Tiering can reduce storage costs by 40-68% with no retrieval latency penalty for rare access.

### Long-Term (Phase 3 — Future Roadmap)

11. **Lake Formation Migration:** Migrate from IAM/bucket-policy data governance to AWS Lake Formation for column-level access control, automated data lineage tracking, and centralized permission management. This enables future scenarios such as district-specific data access for TEA regional education service centers.

12. **AWS CDK Migration:** Evaluate migrating from raw CloudFormation YAML to AWS CDK (TypeScript or Python) for higher-level constructs, stronger type checking, unit-testable infrastructure, and better handling of complex cross-stack dependencies.

13. **Data Freshness API:** Build a lightweight Lambda + API Gateway endpoint that returns the current pipeline status (last successful run timestamp, data zones currency, SPICE refresh status) as a JSON health API. Embed this status in the QuickSight dashboard header.

14. **Multi-Year Schema Evolution Strategy:** Define a formal schema evolution policy for the curated tables (e.g., additive column changes are non-breaking; column renames require a migration job and a version bump in the table name). Implement this policy as a documented runbook and enforce it in the ETL code review checklist.

15. **Expanded Data Sources:** Evaluate integrating additional TEA datasets (chronic absenteeism rates, STAAR assessment results, teacher retention rates) into the same pipeline using the established raw → processed → curated pattern. The S3 prefix structure and CloudFormation parameterization are designed to support this expansion with minimal new infrastructure.

---

*Architecture document prepared for Texas Graduate Rates Data Pipeline. Last updated: 2026-04-17. Architecture version: 1.0 (Phase 1 MVP + Phase 2 Roadmap).*
