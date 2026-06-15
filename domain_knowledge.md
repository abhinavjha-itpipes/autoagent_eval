## assets_inspections_observations_fundamentals

Asset:
The physical infrastructure component that is being managed, maintained, and evaluated.

Examples/Context:
Sewer mains, lateral lines, and access points.

Inspection:
The formal event or process of examining an asset at a specific point in time to evaluate its overall condition.

Examples/Context:
A CCTV survey of a sewer main that produces a continuous video, a header detailing the survey conditions, and an inspection log.

Observation:
A specific feature, structural defect, or operational condition recorded at a distinct distance during an inspection.

Examples/Context:
Specific PACP/LACP/MACP codes assigned to findings, such as fractures (F), root intrusion (RM), infiltration (I), or tap locations (T).

PACP (Pipeline Assessment Certification Program):
The standard used for evaluating and coding the condition of mainline sewer pipes. It provides a comprehensive dictionary of alphanumeric codes (like the ones mentioned earlier) to consistently document structural defects, operational issues, and construction features within a pipe.

LACP (Lateral Assessment Certification Program):  
The standard used for evaluating and coding the condition of laterals connected to sewer mains and access points. It provides a comprehensive dictionary of alphanumeric codes (like the ones mentioned earlier) to consistently document structural defects, operational issues, and construction features within laterals.

MACP (Manhole Assessment Certification Program):
The standard specifically designed for evaluating manholes and access points. Because manholes have different structural components (like cones, walls, benches, and channels) than standard pipes, MACP provides a specialized set of codes to assess these specific vertical structures.

ml_assets:
The ml_assets table contains physical mainline pipe/line asset records.

ml_inspections:
The ml_inspections table contains inspection records for mainline assets in ml_assets.

ml_observations:
The ml_observations table contains observations associated with the inspections done on the mainline assets in ml_assets.

Relationship:
An asset can have multiple inspections. Inside each inspection there can be multiple observations.

Observation vs defect:
Observations are not strictly limited to defects. In NASSCO standard coding, an observation is simply a standardized record of anything noteworthy inside the pipe. NASSCO breaks it into 4 main groups Structural, Operational & Maintenance (O&M), Construction Features, and Miscellaneous Features. Structural and Operational & Maintenance (O&M) are defects. Construction Features and Miscellaneous Features are not defects.

User language such as "TV" or "TV'd" is another word for inspection or inspected. For example, "What lines did we TV this year?" means "Which mainline assets did we inspect this year?". Similarly "line" is the same as saying mainline asset.


## column_definitions_and_value_meanings

### ml_assets

#### ml_id
Definition:
Internal technical identifier for a mainline asset record.

Use for:
Joining a mainline asset to related inspection records, deduplicating assets within an instance, and referencing the row programmatically. Do not treat this as the customer-facing pipe segment name unless confirmed.

#### instance_id
Definition:
Identifier for the ITpipes client/site/database instance that the asset belongs to.

Use for:
Filtering all asset, inspection, and observation queries to a specific customer instance. This is required in multi-instance datasets to avoid mixing records from different clients.

#### project_id
Definition:
Identifier for the project context associated with the mainline asset.

Use for:
Grouping assets by project, job, import batch, or client-defined project structure. Use this when answering project-level questions rather than citywide or instance-wide questions.

#### owner
Definition:
Refers to the owner of the asset, typically a municipality or utility district
that is legally responsible for the performance of the system. For private systems, this field would identify an individual or industrial/commercial organization.

Use for:
Identifying asset ownership, reporting by owning agency, filtering assets by responsible organization, or distinguishing assets when multiple owners exist within the same dataset.

#### pipe_segment
Definition:
Business-facing identifier for the mainline pipe segment. This is generally equivalent to the Pipe Segment Reference / PSR concept in PACP-style mainline data.

Use for:
Referencing the asset in user-facing answers, reports, filters, and lookups. Do not use pipe_segment as the unique key for counting distinct lines or assets. It may be null, repeated, or insufficient by itself. For distinct mainline asset/line counts, use ml_assets.ml_id.

#### location
Definition:
Physical setting or surface context where the pipe segment is located.

Use for:
For broad classification of where the pipe is located, such as Alley, Building, Creek, Ditch, Easement/Right of Way, Parking Lot, Railway, Sidewalk, Woods, Yard, or roadway classifications like Main Highway - Urban, Secondary Road, and Local/Rural Street.

#### location_details
Definition:
Free-text or supplemental description of the asset location.

Use for:
Includes specific placement details, such as addresses, nearby landmarks, directional offsets, manhole placement notes, street names, work order references, local notes, or miscellaneous field-entered context.

#### city
Definition:
City, municipality, or jurisdiction where the mainline asset is located.

Use for:
Filtering, grouping, and reporting assets by city or jurisdiction.

#### street
Definition:
Street, road, route, or named area associated with the pipe segment.

Use for:
Answering location-based questions such as “which assets are on this street,” “which streets have the most defects,” or “what inspections happened on this road.” This is often one of the most useful human-readable location fields.

#### asset_use
Definition:
Specific source-provided description of the pipe segment's intended service or use. This field preserves the original terminology supplied by the source system, inspection template, or client dataset.

Use for:
Use when the exact source label matters, such as distinguishing between Sanitary Sewage Pipe, Stormwater Pipe, Force Main, Dam Pipe, Process Pipe, Combined Pipe, Not Known, or Other. Because values may contain duplicates, inconsistent casing, spelling variations, or client-specific categories, this field should not be used for high-level grouping without normalization.

#### asset_use_type
Definition:
Standardized high-level service category derived from asset_use.

Use for:
Use for consistent grouping, filtering, reporting, and agent reasoning across assets. This field normalizes the raw asset_use values into broad service categories such as Sanitary, Storm, Combined, and Other.

#### pipe_material
Definition:
Specific source-provided pipe material value for the mainline asset. This may be a full material name, abbreviation, legacy code, or client/template-provided material label.

Use for:
Use when the exact recorded material matters, such as distinguishing RCP from non-reinforced Concrete Pipe, CIP from DIP, or PVC from HDPE. Because values may contain abbreviations, casing variations, duplicate meanings, unknown values, nulls, and source-specific or invalid codes (for example, 26), this field should not be used for broad material grouping without normalization.

#### pipe_material_type
Definition:
Standardized high-level material category derived from pipe_material.

Use for:
Use for consistent grouping, filtering, reporting, analytics, and agent reasoning by material family. This field normalizes raw pipe_material values into broader material categories, making it the preferred field when the exact source-provided material designation is not required.

#### pipe_shape
Definition:
Cross-sectional shape of the pipe.

Use for:
Interpreting pipe dimensions and understanding asset geometry. For circular pipes, pipe_height is typically the nominal diameter. For non-circular pipes, use both pipe_height and pipe_width.

#### pipe_height
Definition:
Vertical internal dimension of the pipe.

Use for:
Determining pipe size. For circular pipes, this usually represents diameter. For non-circular pipes, this represents the vertical measurement. Confirm the unit for the specific source system before converting or comparing across datasets.

#### pipe_width
Definition:
Horizontal internal dimension of the pipe.

Use for:
Determining pipe size for non-circular pipe shapes. For circular pipes, this may be equal to pipe_height, blank, or unused depending on source mapping. Confirm unit and population behavior before using in calculations.

#### section_length
Definition:
Total asset length of the pipe segment.

Use for:
Asset-level length calculations, coverage analysis, and comparison against inspected length. Do not confuse this with inspection-specific footage or surveyed length, which belongs in inspection-level data.

#### year_constructed
Definition:
Year the pipe asset was constructed or installed.

Use for:
Age-based analysis, prioritization, asset lifecycle reporting, and condition-risk modeling. Null means the construction year is unknown or unavailable.

#### us_mh
Definition:
Upstream manhole or upstream access point identifier for the pipe segment.

Use for:
Identifying the upstream endpoint of the mainline segment. Use together with ds_mh to describe pipe connectivity and segment direction.

#### us_rimtograde
Definition:
Upstream rim-to-grade measurement.

Use for:
Understanding vertical relationship between the upstream manhole rim and surrounding grade. Use cautiously because units and zero-value semantics should be confirmed for the source.

#### us_gradetoinvert
Definition:
Upstream grade-to-invert measurement.

Use for:
Estimating depth from grade/reference surface to the pipe invert at the upstream end. Use in depth, slope, and asset profile analysis only after confirming units.

#### us_rimtoinvert
Definition:
Upstream rim-to-invert measurement.

Use for:
Estimating vertical depth from upstream manhole rim to pipe invert. Useful for manhole/pipe profile context, but units should be confirmed.

#### ds_mh
Definition:
Downstream manhole or downstream access point identifier for the pipe segment.

Use for:
Identifying the downstream endpoint of the mainline segment. Use with us_mh to describe connectivity, segment direction, and upstream/downstream relationships.

#### ds_rimtograde
Definition:
Downstream rim-to-grade measurement.

Use for:
Understanding vertical relationship between the downstream manhole rim and surrounding grade. Use cautiously until units and null/zero behavior are confirmed.

#### ds_gradetoinvert
Definition:
Downstream grade-to-invert measurement.

Use for:
Estimating depth from grade/reference surface to the pipe invert at the downstream end. Useful for profile and slope-related analysis after unit confirmation.

#### ds_rimtoinvert
Definition:
Downstream rim-to-invert measurement.

Use for:
Estimating vertical depth from downstream manhole rim to pipe invert. Use in endpoint profile analysis, but confirm units before calculations.

#### sync_status
Definition:
Operational sync state of the mainline asset record.

Use for:
Determining whether the asset successfully synced between systems. This is an ITpipes operational metadata field, not a NASSCO asset property.

#### sync_date
Definition:
Timestamp when the asset record was last synced.

Use for:
Data freshness checks, sync diagnostics, and determining when asset information last moved between systems.

#### sync_retry_count
Definition:
Number of sync retry attempts associated with the asset record.

Use for:
Identifying records that may have encountered sync issues. Higher values may indicate repeated sync failures or unstable sync behavior.

#### creation_date
Definition:
Timestamp when the asset record was created in the source system.

Use for:
Understanding when the database record was created. Do not interpret this as the physical construction date of the pipe; use year_constructed for that.

#### last_modified_date
Definition:
Timestamp when the asset record was last modified in the source system.

Use for:
Detecting recent edits, data updates, or asset corrections. Useful in audit and data quality workflows.

#### \_etl_timestamp
Definition:
Timestamp when the ETL or data extraction process processed this row.

Use for:
Determining when the analytics/export pipeline last handled the record. This is pipeline metadata, not an asset lifecycle field.

#### \_etl_metadata
Definition:
Serialized metadata produced by the ETL/export process.

Use for:
Debugging data lineage, source extraction, batch processing, or transformation behavior. The exact structure depends on the ETL implementation, so inspect sample values before relying on specific keys.

### ml_inspections

#### mli_id
Definition:
Unique technical identifier for a mainline inspection record.

Use for:
Identifying a specific inspection and joining inspection records to observation records in ml_observations.

#### ml_id
Definition:
Identifier of the mainline asset that this inspection belongs to.

Use for:
Joining ml_inspections back to ml_assets so the inspection can be tied to the inspected pipe segment.

#### instance_id
Definition:
Identifier for the customer/site/database instance that owns the inspection record.

Use for:
Scoping queries to the correct customer instance and preventing records from different instances from being mixed.

#### project_id
Definition:
Identifier for the project context associated with the inspection.

Use for:
Grouping inspections by project, job, import batch, or client-defined project structure.

#### customer
Definition:
Entity that requested the inspection, especially if different from the asset owner. This may be a municipality, utility, consultant, contractor, department, or division.

Use for:
Filtering/reporting inspections by the organization the survey was performed for. Do not treat this as the operator, inspector, reviewer, or field crew name.

#### current_status
Definition:
Current workflow status of the inspection record.

Use for:
Tracking whether an inspection is complete, submitted, needs review, invalid, or otherwise in a workflow state. Normalize casing before filtering.

#### additional_info
Definition:
Supplemental free-text information about the inspection.

Use for:
Capturing miscellaneous inspection context, exceptions, notes, or condition details that do not fit structured fields. May not be useful. 

#### reason_of_inspection
Definition:
Reason or purpose for performing the inspection.

Use for:
Filtering inspections by program type, inspection purpose, or project phase.

#### remark
Definition:
General free-text remarks associated with the inspection.

Use for:
Recording inspection-level comments, notes, or special circumstances. The 'NOV' and 'UNMAPPED' values have no meaning, so don't rely on it. 

#### cleaned
Definition:
Cleaning status, cleaning method, or cleaning level associated with the inspection.

Use for:
Determining whether the line was cleaned before inspection and what type or intensity of cleaning occurred.

#### cleaned_date
Definition:
Date/time when cleaning occurred.

Use for:
Relating cleaning activity to the inspection timeline and determining whether cleaning occurred before the survey.

#### start_time
Definition:
Timestamp when the inspection/survey started.

Use for:
Calculating inspection duration, productivity, and start-time reporting.

#### end_time
Definition:
Timestamp when the inspection/survey ended.

Use for:
Calculating inspection duration and identifying incomplete or unusually long/short inspections.

#### is_completed
Definition:
UNRELIABLE Boolean flag indicating whether the inspection is marked complete filled out by some operators and not filled out by others.

Use for:
UNRELIABLE do not use it to determine whether an inspection is complete or not, use current_status instead. 

#### inspection_date
Definition:
Date/time when the inspection was performed.

Use for:
Time-based reporting, such as when inspections are conducted, monthly footage totals, or latest inspection lookups.

#### inspected_length
Definition:
Length actually surveyed/televised during this inspection.

Use for:
Calculating inspected footage, production totals, monthly footage, and coverage against ml_assets.section_length. This is inspection-level surveyed length, not asset design length.

#### inspection_direction
Definition:
Direction of camera travel through the pipe segment during the inspection.

Use for:
Interpreting observation distances, upstream/downstream context, and reverse inspection workflows.

#### inspection_name
Definition:
Source-provided inspection label or identifier-like value. In this dataset, values are often UUID-like strings, are not necessarily human-readable, may repeat across multiple inspection records, and may be NULL.

Use for:
Displaying, searching, or grouping by the recorded inspection_name value when the user explicitly asks about inspection names. Do not use inspection_name as the unique inspection key, inspection record count,
event count, or session count; use ml_inspections.mli_id as the unique inspection record identifier.

#### inspection_status
Definition:
NASSCO status for the inspection.

Use for:
Determining whether the inspection is complete in the NASSCO sense. Do not treat this as final approval, QC completion, or workflow closure. Use current_status instead.

#### qmr
Definition:
Quick Maintenance Rating / quick O&M rating derived from inspection observations.

Use for:
Quickly identifying inspections with maintenance-related issues.

#### qor
Definition:
Quick Overall Rating derived from inspection observations.

Use for:
Quick overall condition prioritization across inspections.

#### qsr
Definition:
Quick Structural Rating derived from inspection observations.

Use for:
Identifying inspections with significant structural defects or structural review priority.

#### mpr
Definition:
Maintenance Pipe Rating score.

Use for:
Ranking inspections by maintenance or O&M condition severity.

#### opr
Definition:
Overall Pipe Rating score.

Use for:
Ranking inspections by combined/overall pipe condition.

#### spr
Definition:
Structural Pipe Rating score.

Use for:
Ranking inspections by structural condition severity.

#### mpri
Definition:
Maintenance Pipe Rating Index.

Use for:
Normalized or indexed maintenance-priority scoring and O&M-focused analysis.

#### opri
Definition:
Overall Pipe Rating Index.

Use for:
Normalized or indexed overall condition scoring.

#### spri
Definition:
Structural Pipe Rating Index.

Use for:
Normalized or indexed structural condition scoring.

#### reverse_setup
Definition:
Boolean flag indicating whether the inspection used a reverse setup workflow.

Use for:
Identifying inspections performed from the reverse direction or using reverse counter behavior. This matters when interpreting distances, direction, and observation context. NULL is to be considered as a standard inspection i.e not reverse.

#### reviewed_by
Definition:
User or reviewer who reviewed the inspection. This is who would be considered as the operator behind the inspection. 
		
Use for:
For figuring out who the operator behind the inspection is. QA/QC workflows, review tracking, approval status, and filtering inspections that still need review.

#### sheet_number
Definition:
Sheet, page, or form sequence number associated with the inspection.

Use for:
Legacy reporting, printed forms, or export organization. Values like 0 through 8 suggest sheet/page indexing rather than condition scoring.

#### total_gallons
Definition:
Total gallons associated with the inspection used for grouting inspections, where a specialized rover will fill gaps in the pipe with grout.

Use for:
Quantity reporting for inspection workflows that record gallons. Do not treat as a general inspection score.

#### weather
Definition:
Weather or ground condition during the inspection.

Use for:
Providing environmental context, especially for infiltration/inflow analysis or inspections affected by wet-weather conditions.

#### wo_number
Definition:
Work order number associated with the inspection.

Use for:
Linking inspections to work management systems, service requests, assignments, or maintenance workflows.

#### wo_status
Definition:
Status of the associated work order.

Use for:
Determining whether the related work order is open, closed, or unset.

#### qc_status
Definition:
Quality control, processing, or review status for the inspection.

Use for:
Filtering inspections by QA/QC state, identifying records needing review, and finding records with media or validation problems.

#### situation
Definition:
Miscellaneous inspection context field. In this dataset, it appears overloaded and inconsistently used.

Use for:
Ad hoc context only after validation. Values include date-like strings such as 20260105 denoting the day the project was submitted to services, as well as context/location-like values such as Gate 5 Road and Loudoun. Do not treat this as a clean NASSCO status, date, or location field without normalization.

#### sync_status
Definition:
Sync state of the inspection record.

Use for:
Determining whether the inspection record successfully synced between systems.

#### sync_date
Definition:
Timestamp when the inspection record last synced.

Use for:
Data freshness checks and sync troubleshooting.

#### sync_retry_count
Definition:
Number of sync retry attempts associated with the inspection record.

Use for:
Identifying inspections with repeated sync issues.

#### creation_date
Definition:
Timestamp when the inspection record was created in the source system.

Use for:
Record lifecycle analysis, audit workflows, and distinguishing creation time from actual inspection_date.

#### last_modified_date
Definition:
Timestamp when the inspection record was last modified in the source system.

Use for:
Tracking recent edits, updates, corrections, and data freshness.

#### \_etl_timestamp
Definition:
Timestamp when the ETL pipeline processed the inspection row.

Use for:
Analytics lineage, extraction freshness, and pipeline debugging.

#### \_etl_metadata
Definition:
Serialized JSON metadata from the ETL process describing source lineage for the inspection row.

Use for:
Tracing the row back to its source system/database. Observed keys include server_host, client_name, database_name, and source_mli_id. Use source_mli_id for source-system reconciliation, not as the analytics primary key.

### ml_observations

#### mlo_id
Definition:
Unique technical identifier for a mainline observation record.

Use for:
Identifying a specific observation row and joining to observation-level media or downstream derived tables. This is the observation-level primary identifier in the analytics model.

#### mli_id
Definition:
Identifier of the mainline inspection that this observation belongs to.

Use for:
Joining an observation back to its parent inspection in ml_inspections. Use mli_id when answering questions about all observations within a specific inspection.

#### instance_id
Definition:
Identifier for the customer/site/database instance that owns the observation record.

Use for:
Scoping queries to the correct customer instance. Always include this when querying multi-instance datasets to avoid mixing observations from different customers or databases.

#### project_id
Definition:
Identifier for the project/database context associated with the observation.

Use for:
Grouping or filtering observations by project, database, import batch, or client project context.

#### observation_type
Definition:
High-level observation rating type, indicating whether the observation belongs to an operations/maintenance category or a structural category.

Use for:
Separating observations into NASSCO-style condition families for scoring, filtering, and prioritization.

#### code
Definition:
Observation code recorded for the condition, feature, or general observation.

Use for:
Identifying what was observed. This is the most important field for determining the observation’s semantic meaning. Use code rather than grade as the primary identifier because some observations are non-defects and some defect rows may have null or missing grades.

#### code_text
Definition:
Human-readable description of the observation code.

Use for:
Displaying observations in user-facing responses and supporting keyword searches such as “fracture,” “deposit,” “root,” or “tap.”

#### grade
Definition:
Severity grade assigned to the observation, typically following PACP-style defect grading where higher values represent more severe conditions.

Use for:
Severity filtering, high-priority defect identification, and inspection-level scoring. Use carefully: not every observation is a defect, and null/zero grades may indicate a non-defect, an ungraded condition, or incomplete mapping.

#### value_1st_dimension
Definition:
First numeric measurement value associated with the observation code.

Use for:
Code-specific measurements such as size, depth, diameter, opening, width, displacement, or another first required measurement. The exact meaning depends on the selected code.

#### value_2nd_dimension
Definition:
Second numeric measurement value associated with the observation code.

Use for:
Code-specific secondary measurements where required, such as a second dimension, height/width pair, intrusion dimension, or other supporting measurement. The exact meaning depends on the selected code.

#### value_percent
Definition:
Percentage value associated with the observation code.

Use for:
Recording percent-based observations such as percent water level, percent blockage, percent cross-sectional loss, or other code-specific percentage values. Do not assume the same meaning for every code; interpretation is code-dependent.

#### remarks
Definition:
General free-text remarks associated with the observation.

Use for:
Capturing additional field notes, clarifications, reviewer comments, unusual conditions, or context that cannot be represented by structured fields.

#### clock_from
Definition:
Starting clock-face position of the observation around the pipe circumference.

Use for:
Describing where the observation begins around the pipe wall. NASSCO-style observations use clock positions to describe circumferential location.

#### clock_to
Definition:
Ending clock-face position of the observation around the pipe circumference.

Use for:
Describing where the observation ends around the pipe wall. For defects spanning a circumferential range, use clock_from and clock_to together.

#### distance
Definition:
Distance from the inspection start point to the observation location.

Use for:
Ordering observations spatially and locating defects/features along the pipe. Interpret distance relative to the inspection start point and inspection direction, not automatically as absolute distance from the upstream manhole.

#### continuous
Definition:
Continuous-defect sequence marker indicating that an observation is part of a continuous condition interval rather than only a single point observation.

Use for:
Pairing start and finish records for continuous defects such as cracks, fractures, roots, infiltration, deposits, lining features, or other conditions that extend over a length of pipe.

#### is_reverse
Definition:
Boolean flag indicating whether the observation is associated with reverse inspection handling.

Use for:
Interpreting observation distance or orientation when the inspection was performed in reverse direction. Use with ml_inspections.inspection_direction and ml_inspections.reverse_setup. NULL is to be considered as a standard inspection i.e not reverse.

#### is_joint
Definition:
Boolean flag indicating whether the observation is located at or associated with a pipe joint.

Use for:
Filtering joint-related observations and applying joint-specific reasoning. Some conditions have joint-specific forms, such as roots at joint, infiltration at joint, or joint offset.

#### digital_time
Definition:
Numeric elapsed video time associated with the observation in seconds. 

Use for:
Synchronizing observations to video playback or ordering observations by video timeline.

#### vcr_time
Definition:
Video timestamp string associated with the observation.

Use for:
Displaying or locating the observation in the inspection video using a human-readable or legacy timestamp.

#### \_etl_timestamp
Definition:
Timestamp when the ETL pipeline processed the observation row.

Use for:
Data lineage, extraction freshness, and pipeline debugging. This is not an inspection timestamp and should not be used as the observation time in the video or in the field.

#### \_etl_metadata
Definition:
Serialized JSON metadata from the ETL process describing source lineage for the observation row.

Use for:
Tracing an observation back to its source database and original source record.

#### code_family
Definition:
Derived high-level family classification for the observation code.

Use for:
Grouping observations into broad NASSCO-style or analytics-friendly categories, especially for structural versus O&M analysis.

#### code_group
Definition:
Derived semantic group for the observation code.

Use for:
Grouping similar codes into useful categories for analytics, reporting, filtering, and agent reasoning.

#### is_defect
Definition:
Derived boolean indicating whether the observation should be treated as a defect for analytics and reporting.

Use for:
Filtering defect-only observations, defect counts, severity analysis, prioritization, and avoiding non-defect observations such as access points, general observations, water level markers, or survey control records.