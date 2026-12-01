


from collections import Counter, defaultdict


import csv


from datetime import datetime, timedelta



import json


from pathlib import Path


import re


import data_ingestion_and_profiling as task1


BASE = Path(__file__).resolve().parent


OUTPUT = BASE / "task2_output"


MAPPING = BASE / "task2_field_mapping.csv"


SOURCE_COLUMNS = dict(zip("ABCD", ["source_A_TXT", "source_B_CSV", "source_C_XML", "source_D_JSON"]))


# recognize documented missing markers; literal none text is deliberately excluded.
MISSING = {"", "na", "n/a", "null", "nan", "k.a.", "未記録", "-"}


NUMBERS = {
    'body_temperature': (25, 45),

    'heart_rate': (1, 300),

    'respiratory_rate': (1, 100),

    'oxygen_saturation': (0, 100),

    'pain_level': (0, 10),

    'triage_priority_level': (1, 5),

    'duration_minutes': (1, 10080),

    'capacity_beds': (1, 10000),

    'bed_number': (1, 10000),

    'result_value': (None, None),
}

# allow decimals only for temperature, oxygen saturation, and result values.
INTEGER_FIELDS = set(NUMBERS) - {"body_temperature", "oxygen_saturation", "result_value"}


NAME_FIELDS = {"full_name", "nurse_name", "physician_name", "radiologist_name", "responsible_physician"}


EVENTS = {
    'assessments': 'assessment',

    'diagnoses': 'diagnosis',

    'clinical_notes': 'note',

    'diagnostic_orders': 'request',

    'diagnostic_examinations': 'examination',

    'radiology_examinations': 'examination',

    'radiology_reports': 'report',

    'surgical_procedures': 'procedure',

    'discharge_records': 'discharge',
}
# requiredness is an explicit project policy; optional fields are retained as null.


REQUIRED = {
    'hospital_units': 'unit_name unit_type ward capacity_beds',

    'nurses': 'nurse_name',

    'physicians': 'physician_name',

    'radiologists': 'radiologist_name',

    'icd9_dictionary': 'diagnosis_title description',

    'patients': 'full_name date_of_birth gender life_status',

    'admissions': 'admission_date admission_time admission_type admission_source admission_status visit_reason is_followup',

    'assessments': 'assessment_date assessment_time triage_priority_level',

    'unit_stays': 'unit_type ward entry_date entry_time',

    'diagnoses': 'diagnosis_date diagnosis_time diagnosis_type',

    'clinical_notes': 'note_date note_time medical_condition note_type note_contents',

    'diagnostic_orders': 'request_date request_time priority requested_examination order_status',

    'diagnostic_examinations': 'examination_date examination_time examination_type examination_status',

    'radiology_examinations': 'examination_date examination_time examination_type examination_status',

    'radiology_reports': 'report_date report_time findings',

    'surgical_procedures': 'procedure_date procedure_time procedure_type duration_minutes',

    'discharge_records': 'discharge_date discharge_time discharge_destination patient_condition',

    'discharge_summaries': 'admission_reason recommendations',
}



def category_map(groups):


    return {alias.casefold(): standard for standard, aliases in groups.items()
            for alias in [standard] + aliases}


# translate source labels into common categories; unsupported labels require review.
CATEGORIES = {

    'admission_type': category_map({
        'Emergency': ['Notfall', '緊急'],

        'Elective': ['Geplant', '予定'],
    }),


    'admission_source': category_map({
        'Emergency Department': ['Notaufnahme', '救急外来', 'ED'],
        'Physician Referral': ['Arztüberweisung', '医師紹介', 'PHYSICIAN_REFERRAL'],
        'Hospital Transfer': ['Krankenhausverlegung', '転院', 'HOSPITAL_TRANSFER'],
    }),
    'gender': category_map({
        'Male': ['M', '男'],

        'Female': ['F', '女'],

        'Other': ['X', 'その他'],
    }),


    'life_status': category_map({
        'Alive': ['Lebend', '生存'],

        'Deceased': ['Verstorben', '死亡', 'DEAD'],
    }),


    'diagnosis_type': category_map({
        'Primary': ['Haupt', '主'],

        'Secondary': ['Neben', '副'],
    }),


    'unit_type': category_map({
        'ED': ['Notaufnahme', '救急', 'EMERGENCY'],

        'General Ward': ['Normalstation', '一般病棟', 'WARD'],

        'ICU': ['Intensivstation', '集中治療'],
        'MICU': [], 'SICU': [], 'CCU': [],

        'Surgical Ward': ['Chirurgie', '外科病棟', 'SURGICAL'],

        'Recovery': ['Aufwachraum', '回復室'],
    }),


    'priority': category_map({
        'Routine': ['Normal', '通常', 'LOW'],

        'Urgent': ['Hoch', '緊急', 'HIGH'],

        'Stat': ['Sofort', '至急', 'CRITICAL'],
    }),


    'admission_status': category_map({
        'Closed': ['Completed', 'Discharged'],

        'Open': ['Active', 'Admitted'],
    }),


    'order_status': category_map({
        'Completed': [],

        'Pending': [],

        'Cancelled': ['Canceled'],
    }),


    'examination_status': category_map({
        'Completed': [],

        'Pending': [],

        'Cancelled': ['Canceled'],
    }),


    'temperature_unit': category_map({
        'C': ['°C', 'Celsius'],

        'F': ['°F', 'Fahrenheit'],
    }),
}



def read_schema():


    schema = defaultdict(dict)


    with MAPPING.open(encoding="utf-8-sig", newline="") as file:


        for item in csv.DictReader(file):


            schema[item["entity"]][item["canonical_field"]] = item


    keys = {entity: next(field for field, item in fields.items() if item["primary_key"] == "True")
            for entity, fields in schema.items()}


    foreign = {entity: {field: item["foreign_key_target"] for field, item in fields.items()
                        if item["foreign_key_target"]} for entity, fields in schema.items()}


    foreign["discharge_records"]["secondary_icd9_code"] = "icd9_dictionary"


    required = {entity: set(REQUIRED[entity].split()) | {keys[entity]} | set(foreign[entity])
                for entity in schema}

# allow missing assigned nurse/physician links in patient records.
    required["patients"] -= {"nurse_id", "physician_id"}  # optional assigned professionals.

# do not require a secondary diagnosis for every discharge.
    required["discharge_records"].discard("secondary_icd9_code")


    return dict(schema), keys, foreign, required



def save_csv(path, rows, fields):


    path.parent.mkdir(parents=True, exist_ok=True)


    with path.open("w", encoding="utf-8-sig", newline="") as file:


        writer = csv.DictWriter(file, fieldnames=fields)


        writer.writeheader()


        writer.writerows(rows)



def fingerprint(value):


    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)





def load_sources(schema):


    sources = {}


    log_path = OUTPUT / "ingestion_errors.jsonl"


    with log_path.open("w", encoding="utf-8") as log:


        for source, (folder, _) in task1.SOURCES.items():


            directory = task1.RAW / folder


            if source in "AB":


                extension, delimiter = ("txt", "|") if source == "A" else ("csv", ",")


                tables = {entity: task1.load_table(directory / f"{entity}.{extension}", delimiter, source, log)
                          for entity in schema}


                unexpected = {p.stem for p in directory.glob(f"*.{extension}")} - schema.keys()


                if unexpected:


                    task1.log_error(log, source, directory, "entities", f"Unmapped entities: {unexpected}")
            else:


                tables = task1.load_nested(directory / ("hospital.xml" if source == "C" else "hospital.json"), source, log)


                if tables.keys() != schema.keys():


                    task1.log_error(log, source, directory, "entities", "Entity set differs from mapping")


            sources[source] = tables


    if log_path.stat().st_size:


        raise ValueError("Input could not be completely loaded. See task2_output/ingestion_errors.jsonl; no new cleaned outputs written.")


    return sources



def convert_value(field, value, source):


    if value is None or (isinstance(value, str) and value.strip().casefold() in MISSING):

# represent absent information as none without inventing a replacement.
        return None


    text = re.sub(r"\s+", " ", str(value)).strip()

# treat hospital-local identifiers separately from clinical codes.
    if field.endswith("_id"):

# require a positive digit-only local id and reject booleans.
        if isinstance(value, bool) or not re.fullmatch(r"[0-9]+", text) or int(text) < 1:


            raise ValueError("Expected positive local integer identifier")


        return str(int(text))

# preserve icd-9 codes as strings so leading zeros and dots survive.
    if "icd9" in field:

# numeric icd-9 input may already have lost significant formatting.
        if not isinstance(value, str):

# reject numeric codes instead of reconstructing a potentially incorrect code.
            raise ValueError("ICD-9 must be supplied as text; lost leading zeros cannot be reconstructed")


        return text  # never convert icd-9 to float.


    if field.endswith("_date") or field in {"date_of_birth", "date_of_death", "follow_up_appointment"}:


        pattern = task1.SOURCES[source][1]

# require exact separators and a four-digit year rather than guessing layouts.
        layouts = {"A": r"\d{4}-\d{2}-\d{2}", "B": r"\d{2}\.\d{2}\.\d{4}",
                   "C": r"\d{4}/\d{2}/\d{2}", "D": r"\d{2}/\d{2}/\d{4}"}


        if not re.fullmatch(layouts[source], text):

# reject unexpected or ambiguous layouts for manual review.
            raise ValueError("Invalid or ambiguous date layout; no date guessing")


        return datetime.strptime(text, pattern).date().isoformat()


    if field.endswith("_time"):


        if source == "B":


            text = text.replace(".", ":")


        if not re.fullmatch(r"\d{2}:\d{2}(:\d{2})?", text):


            raise ValueError("Invalid time layout")


        return datetime.strptime(text, "%H:%M:%S" if text.count(":") == 2 else "%H:%M").strftime("%H:%M:%S")


    if field == "is_followup":


        if text.casefold() not in {"yes", "no", "ja", "nein", "true", "false", "1", "0"}:

# do not automatically turn an unrecognized boolean token into false.
            raise ValueError("Unknown boolean token")


        return text.casefold() in {"yes", "ja", "true", "1"}


    if field in CATEGORIES:


        if text.casefold() not in CATEGORIES[field]:

# require review instead of inventing an unfamiliar category's meaning.
            raise ValueError("Unknown category; mapping requires review")


        return CATEGORIES[field][text.casefold()]


    if field in NUMBERS:

# reject nonnumeric, boolean or non-finite measurements.
        if not task1.numeric(value):


            raise ValueError("Invalid/non-finite number")


        result = float(value)

# whole-number fields must not contain a fractional component.
        if field in INTEGER_FIELDS and not result.is_integer():

# do not round an unexpected fractional value into a made-up integer.
            raise ValueError("Expected a whole number")
# temperature is range-checked after unit conversion.


        low, high = NUMBERS[field]


        if field != "body_temperature" and low is not None and not low <= result <= high:


            raise ValueError(f"Outside documented range [{low}, {high}]")


        return int(result) if field in INTEGER_FIELDS else result


    if field in NAME_FIELDS and source != "C":


        return text.title()  # synthetic-name display convention; original remains in the raw source.

# keep other text capitalization unchanged after whitespace normalization.
    return text



def normalize(source, entity, raw, schema, required):


    row, errors, changes = {}, [], []


    aliases = {item[SOURCE_COLUMNS[source]] for item in schema[entity].values()}


    if raw.keys() - aliases:


        errors.append("Unmapped fields: " + ", ".join(sorted(raw.keys() - aliases)))


    for field, item in schema[entity].items():


        original = raw.get(item[SOURCE_COLUMNS[source]])


        try:


            row[field] = convert_value(field, original, source)
        except (ValueError, TypeError, OverflowError) as error:


            row[field] = None

# invalid optional numeric measurements may remain in accepted records as null.
            if field in NUMBERS and field not in required[entity]:


                changes.append((field, original, None, f"invalid_optional_to_null: {error}"))
            else:

# other unresolved conversion failures make the record unsuitable for acceptance.
                errors.append(f"{field}: {error}")


    if entity == "assessments":


        temperature, unit = row.get("body_temperature"), row.get("temperature_unit")


        if temperature is not None:


            original = temperature

# convert only readings explicitly labeled fahrenheit.
            if unit == "F":

# calculate celsius using (f - 32) * 5/9, rounded to one decimal place.
                temperature = round((temperature - 32) * 5 / 9, 1)

# flag unknown units or a converted temperature outside the celsius screening range.
            if unit not in {"C", "F"} or not 25 <= temperature <= 45:

# retain the assessment with a null optional temperature.
                row["body_temperature"] = None


                changes.append(("body_temperature", original, None, "invalid_temperature_to_null"))
            else:


                row["body_temperature"] = temperature


            if unit in {"C", "F"}:


                row["temperature_unit"] = "C"


        pressure = row.get("blood_pressure")

# only validate blood pressure when the source supplies a reading.
        if pressure is not None:


            match = re.fullmatch(r"(\d{2,3})\s*/\s*(\d{2,3})", pressure)


            if not match or not 0 < int(match[2]) < int(match[1]) <= 300:

# clear an invalid optional blood-pressure measurement while retaining the assessment.
                row["blood_pressure"] = None


                changes.append(("blood_pressure", pressure, None, "invalid_optional_to_null"))


    for field in required[entity]:

# a missing or failed required value cannot be accepted.
        if row.get(field) is None:


            errors.append(f"Missing required field: {field}")
# store explicit local timestamps without inventing a utc offset.


    for field in list(row):


        if field.endswith("_date") and field[:-5] + "_time" in row:


            prefix = field[:-5]


            date, time = row[field], row[prefix + "_time"]

# detect a date without a time or a time without a date.
            if (date is None) != (time is None):

# flag incomplete pairs instead of assuming midnight or inventing a date.
                errors.append(f"Incomplete date/time pair: {prefix}")


            row[prefix + "_timestamp"] = f"{date}T{time}" if date and time else None


    for field, item in schema[entity].items():


        original = raw.get(item[SOURCE_COLUMNS[source]])


        if type(original) != type(row[field]) or original != row[field]:


            changes.append((field, original, row[field], "standardize_or_null"))


    return row, sorted(set(errors)), changes


# remove confirmed extra copies within a source; quarantine conflicting or uncertain entities.
def find_duplicates(entries, keys):
    """compare exact copies, local duplicates, and conflicts within each source."""


    exact, groups = {}, defaultdict(list)


    for entry in entries:


        scope = (entry["source"], entry["entity"])


        signature = scope + (fingerprint(entry["original"]),)


        if signature in exact:


            entry["status"] = "duplicate_removed"


            entry["reasons"] = [f"Exact duplicate of source record {exact[signature]}"]


            continue


        exact[signature] = entry["record_number"]


        key = entry["cleaned"].get(keys[entry["entity"]])


        if key is not None:


            groups[scope + (key,)].append(entry)


    for group in groups.values():


        if len(group) < 2:


            continue

# different standardized contents under one key indicate an unresolved conflict.
        if len({fingerprint(e["cleaned"]) for e in group}) > 1:


            for entry in group:

# retain uncertain records for manual review instead of accepting an arbitrary version.
                entry["status"] = "quarantined"


                entry["reasons"].append("Conflicting records share the same source-local primary key")

# only error-free records with identical standardized contents can be deduplicated.
        elif not any(e["reasons"] for e in group):


            for entry in group[1:]:


                entry["status"] = "duplicate_removed"


                entry["reasons"] = ["Same source-local key and identical standardized entity"]


    candidates = defaultdict(list)


    for entry in entries:


        row = entry["cleaned"]


        if entry["entity"] == "patients" and entry["status"] is None:

# match patients by insurance number and birth date, never by name alone.
            insurance, birth = row.get("health_insurance_number"), row.get("date_of_birth")

# do not attempt this patient match when identifying information is missing.
            if insurance and birth:


                candidates[(entry["source"], insurance.casefold(), birth)].append(entry)


    for group in candidates.values():

# several surviving ids for the same pair require manual review, not automatic merging.
        if len(group) > 1:


            for entry in group:

# retain uncertain records for manual review instead of accepting an arbitrary version.
                entry["status"] = "quarantined"


                entry["reasons"] = ["Possible duplicate patient: same insurance number and birth date, different local IDs; manual review"]



def stamp(row, prefix):


    value = row.get(prefix + "_timestamp")


    return datetime.fromisoformat(value) if value else None



def relationship_errors(entity, row, index, keys, foreign):


    errors = []


    for field, parent in foreign[entity].items():


        value = row.get(field)

# allow optional null references but require supplied references to resolve.
        if value is not None and value not in index[parent]:


            errors.append(f"Missing accepted parent: {field}={value} -> {parent}")


    admission = index["admissions"].get(row.get("admission_id"))

# the explicit patient id must agree with the patient on the linked admission.
    if admission and row.get("patient_id") and row["patient_id"] != admission["patient_id"]:


        errors.append("Patient/admission identifiers disagree")


    if entity in {"diagnostic_examinations", "radiology_examinations"}:


        order = index["diagnostic_orders"].get(row.get("diagnostic_order_id"))

# require the examination and its order to belong to the same admission.
        if order and order["admission_id"] != row["admission_id"]:


            errors.append("Examination and order belong to different admissions")

# an examination must not occur before the request ordering it.
        if order and stamp(row, "examination") < stamp(order, "request"):


            errors.append("Examination precedes its order")

    if entity == "radiology_examinations":
        parent = index["diagnostic_examinations"].get(row.get("examination_id"))
        if parent and any(parent.get(field) != row.get(field) for field in
                          ("admission_id", "diagnostic_order_id", "examination_type", "examination_timestamp")):
            errors.append("Radiology examination disagrees with parent examination")

    if entity == "patients":
        death = row.get("date_of_death")
        if row.get("life_status") == "Deceased" and not death:
            errors.append("Deceased patient lacks date of death")
        if row.get("life_status") == "Alive" and death:
            errors.append("Living patient has date of death")
        if death and death < row["date_of_birth"]:
            errors.append("Death precedes birth")


    if entity == "discharge_summaries":


        discharge = index["discharge_records"].get(row.get("discharge_record_id"))


        if discharge and discharge["admission_id"] != row["admission_id"]:


            errors.append("Discharge summary and discharge record disagree on admission")


        codes = re.split(r"[;,]\s*", row.get("icd9_code_diagnoses") or "")

# require each nonempty listed diagnosis code to exist in the accepted dictionary.
        if any(code and code not in index["icd9_dictionary"] for code in codes):


            errors.append("Discharge summary refers to an unknown ICD-9 code")


    if entity == "unit_stays":


        unit = index["hospital_units"].get(row.get("hospital_unit_id"))


        if unit and any(row[field] != unit[field] for field in ("unit_type", "ward")):

# flag conflicting unit information rather than choosing which version is true.
            errors.append("Unit stay disagrees with referenced unit type or ward")


    if entity == "radiology_reports":


        examination = index["radiology_examinations"].get(row.get("radiology_examination_id"))


        if examination:


            admission = index["admissions"].get(examination["admission_id"])

# a report must not precede the examination it describes.
            if stamp(row, "report") < stamp(examination, "examination"):


                errors.append("Radiology report precedes its examination")


    if entity == "admissions":


        start, end = stamp(row, "admission"), stamp(row, "discharge")

# a completed admission must have a known discharge timestamp.
        if row["admission_status"] == "Closed" and not end:


            errors.append("Completed admission has no discharge timestamp")

# an open admission must not contradict a supplied discharge timestamp.
        if row["admission_status"] == "Open" and end:


            errors.append("Open admission has a discharge timestamp")

# require discharge after admission, or unit exit after entry.
        if end and end <= start:


            errors.append("Discharge must occur after admission")


        patient = index["patients"].get(row.get("patient_id"))

# an admission cannot occur before the patient's documented birth date.
        if patient and patient["date_of_birth"] > row["admission_date"]:


            errors.append("Admission occurs before patient's birth")

        if patient and patient.get("date_of_death"):
            death = patient["date_of_death"]
            if row["admission_date"] > death or (row.get("discharge_date") and row["discharge_date"] > death):
                errors.append("Admission extends beyond patient death")


    if entity == "unit_stays":


        start, end = stamp(row, "entry"), stamp(row, "exit")

# require discharge after admission, or unit exit after entry.
        if end and end <= start:


            errors.append("Unit exit must occur after entry")

# a stay within a completed admission needs a recorded exit.
        if admission and stamp(admission, "discharge") and not end:


            errors.append("Unit stay in completed admission has no exit timestamp")


    if admission:


        start, end = stamp(admission, "admission"), stamp(admission, "discharge")


        prefixes = ["entry", "exit"] if entity == "unit_stays" else [EVENTS.get(entity)]


        for prefix in prefixes:


            event = stamp(row, prefix) if prefix else None

# require events at/after admission and at/before a known discharge.
            if event and (event < start or (end and event > end)):


                errors.append(f"{prefix} timestamp is outside its admission period")


        if entity == "surgical_procedures":


            finish = stamp(row, "procedure") + timedelta(minutes=row["duration_minutes"])

# the procedure must finish before or at the known discharge time.
            if end and finish > end:


                errors.append("Procedure duration extends beyond discharge")


        if entity == "discharge_records" and stamp(row, "discharge") != end:


            errors.append("Discharge record timestamp disagrees with admission")


        if entity == "discharge_records" and row.get("follow_up_appointment"):

# a follow-up appointment must not have a date before discharge.
            if end and row["follow_up_appointment"] < end.date().isoformat():


                errors.append("Follow-up appointment precedes discharge")


    return sorted(set(errors))


# repeat relationship checks until rejected parents leave no accepted children orphaned.
def validate_relationships(entries, keys, foreign, schema):
    """repeat checks until no accepted record has a rejected parent."""

# repeat because removing a parent can invalidate children during the next pass.
    while True:


        indexes = {source: {entity: {} for entity in schema} for source in task1.SOURCES}


        for entry in entries:


            if entry["status"] is None:


                row = entry["cleaned"]


                indexes[entry["source"]][entry["entity"]][row[keys[entry["entity"]]]] = row


        rejected = []


        for entry in entries:


            if entry["status"] is None:


                errors = relationship_errors(entry["entity"], entry["cleaned"],
                                             indexes[entry["source"]], keys, foreign)


                if errors:


                    rejected.append((entry, errors))

# no new failures means the remaining accepted relationships are stable.
        if not rejected:


            return


        for entry, errors in rejected:

# quarantine these records; the next pass will no longer treat them as parents.
            entry["status"], entry["reasons"] = "quarantined", errors



def write_outputs(entries, schema, required):


    totals = Counter()


    examples, seen_examples = [], Counter()


    cleaned = {source: {entity: [] for entity in schema} for source in task1.SOURCES}


    with (OUTPUT / "quarantine.jsonl").open("w", encoding="utf-8") as quarantine:

        for entry in entries:


            entry["status"] = entry["status"] or "accepted"

            source, entity, status = entry["source"], entry["entity"], entry["status"]


            totals[(source, entity, status)] += 1

            if status == "accepted":


                cleaned[source][entity].append(entry["cleaned"])

            elif status == "quarantined":


                quarantine.write(fingerprint({k: v for k, v in entry.items() if k != "changes"}) + "\n")


            for field, before, after, action in entry["changes"]:

                key = (source, entity, field, action, status)

                if seen_examples[key] < 2:

                    examples.append({
                        "source": source, "entity": entity,
                        "record_number": entry["record_number"], "field": field,
                        "before": fingerprint(before), "after": fingerprint(after),
                        "action": action, "record_outcome": status,
                    })

                    seen_examples[key] += 1


    summaries = []

    for source in task1.SOURCES:

        for entity in schema:

            counts = {state: totals[(source, entity, state)]
                      for state in ("accepted", "quarantined", "duplicate_removed")}

            summaries.append({"source": source, "entity": entity,
                              "input_records": sum(counts.values()), **counts})


            rows = cleaned[source][entity]

            timestamps = sorted({field for row in rows for field in row
                                 if field.endswith("_timestamp")})

            save_csv(OUTPUT / "cleaned" / source / f"{entity}.csv",
                     rows, list(schema[entity]) + timestamps)


    save_csv(OUTPUT / "cleaning_summary.csv", summaries,
             ["source", "entity", "input_records", "accepted", "quarantined", "duplicate_removed"])

    save_csv(OUTPUT / "before_after_examples.csv", examples,
             ["source", "entity", "record_number", "field", "before", "after", "action", "record_outcome"])


    grand = Counter()

    for row in summaries:

        grand.update({key: row[key] for key in
                      ("input_records", "accepted", "quarantined", "duplicate_removed")})


    policies = {
        "record_counts": dict(grand),
        "required_fields": {entity: sorted(fields) for entity, fields in required.items()},
        "missing_markers": sorted(MISSING),
        "category_mappings": CATEGORIES,
        "numeric_screening_ranges": NUMBERS,
        "missing_value_policy": (
            "Documented markers become null. Literal 'None' in allergy/medication text is preserved. "
            "Optional missing values remain null; invalid optional numeric measurements become null. "
            "Missing required fields and other unresolved problems quarantine the record with reasons."
        ),
        "duplicate_policy": (
            "Within each source/entity, remove exact copies and identical standardized records sharing "
            "a local primary key. Quarantine all conflicting versions of the same key. Patients with "
            "the same insurance number and birth date but different IDs require review. Do not merge "
            "by name or by a shared ID across sources. Duplicate removals are counted in the summary."
        ),
        "text_policy": (
            "Collapse whitespace; use title case for synthetic personal names except Japanese names. "
            "Preserve other clinical text capitalization. Apply explicit category mappings."
        ),
        "date_and_timezone_policy": (
            "Use each source's documented date format; reject ambiguous or impossible dates. "
            "Output ISO dates and HH:MM:SS times. No source supplies a time zone: preserve local "
            "wall times, do not assume UTC offsets, and compare chronology within each source only."
        ),
        "numeric_and_unit_policy": (
            "Convert numeric types; enforce documented integer/range rules. Convert Fahrenheit to "
            "Celsius rounded to one decimal. Do not guess missing units or invent measurements. "
            "Retain diagnostic reference-unit because no physical conversion is documented."
        ),
        "clinical_category_policy": (
            "Use the explicit mappings above. Triage priorities use the same integer scale 1-5 in all "
            "sources. The revised synthetic sources explicitly supply admission types, mapped to "
            "Emergency or Elective independently of Open/Closed admission status, with explicit admission-source labels. The cleaner never "
            "infers a missing type; missing required or unknown types require quarantine."
        ),
        "relationship_and_chronology_policy": (
            "Validate references against accepted parents, patient/admission agreement, unit/order "
            "links and event chronology. Quarantine unresolved records; repeat reference checking "
            "after parent removals so no accepted children reference quarantined parents."
        ),
        "output_policy": (
            "Accepted CSV files are grouped by source; empty cells represent null. The example file "
            "contains representative changes. Quarantine retains original and standardized records "
            "with reasons. Raw source files are read only and are never rewritten by this script."
        ),
    }


    (OUTPUT / "cleaning_rules_and_results.json").write_text(
        json.dumps(policies, ensure_ascii=False, indent=2), encoding="utf-8")

    return dict(grand)




def main():


    OUTPUT.mkdir(exist_ok=True)


    schema, keys, foreign, required = read_schema()



    sources = load_sources(schema)


    entries = []


    for source, tables in sources.items():


        for entity, (rows, locations, _, _, _) in tables.items():


            for number, (raw, location) in enumerate(zip(rows, locations), 1):


                cleaned, errors, changes = normalize(source, entity, raw, schema, required)

# preserve provenance and original values; local failures begin in quarantine.
                entries.append({"source": source, "entity": entity, "record_number": number,
                                "location": location, "original": raw, "cleaned": cleaned,
                                "reasons": errors, "status": "quarantined" if errors else None, "changes": changes})


    find_duplicates(entries, keys)

# resolve reference and chronology failures, including cascading parent removals.
    validate_relationships(entries, keys, foreign, schema)


    result = write_outputs(entries, schema, required)




    return result



if __name__ == "__main__":

    main()
