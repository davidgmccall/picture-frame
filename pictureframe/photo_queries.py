"""Read-query construction for photo selection and history, without database state."""


def bind_people(query, params, people):
    """Build the shared people filter using bound SQL parameters."""
    clause = ""
    if people:
        placeholders = ",".join("?" for _ in people)
        clause = (
            # Only generated question-mark placeholders enter the SQL text.
            "and id in (select picture_id from people, person "  # nosec B608
            f"where person_id = person.id and name in ({placeholders}))"
        )
    return query.replace("{people}", clause), tuple(params) + people


TEXT_REVIEW = "text"
TEXT_SKIPPED = (
    "text_only IS 1 AND text_scan_stamp IS NOT NULL "
    "AND text_scan_stamp IS dimensions_file_stamp AND NOT EXISTS "
    "(SELECT 1 FROM text_keeps WHERE text_keeps.path=pictures.path)"
)
_TEXT_EXCLUSION = f"and NOT ({TEXT_SKIPPED}) "


def _review_filter(review):
    if review == TEXT_REVIEW:
        return f"show=1 AND {TEXT_SKIPPED}"
    return "show=0"


def _review_step(row, review, people, *, forward):
    direction, comparison = ("DESC", "<") if forward else ("ASC", ">")
    query = (f"SELECT * FROM pictures WHERE {_review_filter(review)} "  # nosec B608
             f"AND (coalesce(timestamp, ''),id) {comparison} (coalesce(?, ''),?) {{people}} "
             f"ORDER BY coalesce(timestamp, '') {direction}, id {direction} LIMIT 1")
    return bind_people(query, (row["timestamp"], row["id"]), people)


def _review_endpoint(review, people, *, first):
    direction = "DESC" if first else "ASC"
    query = (f"SELECT * FROM pictures WHERE {_review_filter(review)} {{people}} "  # nosec B608
             f"ORDER BY timestamp {direction}, id {direction} LIMIT 1")
    return bind_people(query, (), people)


def eligible_pictures(params, people, *, anniversary=False, skip_text_only=False):
    """Build the ordered eligibility query with optional anniversary filtering."""
    date_filter = "and month == ? and day == ?" if anniversary else ""
    text_filter = _TEXT_EXCLUSION if skip_text_only else ""
    return bind_people(
        # The date filter is selected from two fixed SQL fragments.
        f"select * from pictures where show = 1 "  # nosec B608
        f"and ( lastShownTS < ? or lastShownTS is NULL ) {date_filter} "
        f"{text_filter}{{people}} order by lastShownTS asc, timestamp DESC;",
        params, people,
    )


def eligible_offset_queries(older, people, *, skip_text_only=False):
    """Return count and offset SQL with one shared parameter snapshot."""
    text_filter = _TEXT_EXCLUSION if skip_text_only else ""
    clause, params = bind_people(
        "where show = 1 and (lastShownTS < ? or lastShownTS is NULL) " + text_filter + "{people}",
        (older,), people)
    # Fixed SQL fragments and generated placeholders; values remain bound.
    count = f"select count(*) from pictures {clause}"  # nosec B608
    select = (f"select * from pictures {clause} "  # nosec B608
              "order by lastShownTS asc, timestamp DESC limit 1 offset ?")
    return count, select, params


def shown_index(row, unavailable, review, people):
    """Build the current position count, excluding unavailable paths."""
    if review:
        condition = _review_filter(review)
        if review == TEXT_REVIEW:
            condition += " AND (coalesce(timestamp, ''),id) >= (coalesce(?, ''),?)"
            values = (row["timestamp"], row["id"])
        else:
            condition += " AND timestamp >= ?"
            values = (row["timestamp"],)
    else:
        condition, values = "lastShownTS >= ?", (row["lastShownTS"],)
    if unavailable:
        condition += " and path not in (" + ",".join("?" for _ in unavailable) + ")"
    return bind_people(
        # Condition is fixed SQL plus generated placeholders.
        f"select count(*) from pictures where {condition} {{people}}",  # nosec B608
        (*values, *unavailable), people)


def num_displayed(unavailable, review, people):
    """Build the history or review count with the legacy parameter order."""
    if unavailable:
        clause = "path not in (" + ",".join("?" for _ in unavailable) + ")"
        if review:
            # Exclusion clause contains only generated placeholders.
            query = f"select count(*) from pictures where {_review_filter(review)} and " + clause + " {people}"  # nosec B608
            return bind_people(query, unavailable, people)
        # Preserve the limit before the outer exclusion and parameter order.
        query = ("select count(*) from (select path from pictures where lastShownTS is not NULL "  # nosec B608
                 "{people} order by lastShownTS desc limit 99) where " + clause)
        sql, params = bind_people(query, (), people)
        return sql, (*params, *unavailable)
    if review:
        return bind_people("select count(*) from pictures where " + _review_filter(review) + " {people}", (), people)
    return bind_people(
        "select count(*) from (select 1 from pictures "
        "where lastShownTS is not NULL {people} limit 99)", (), people)


def prior(row, review, people):
    """Build backward navigation for the selected mode."""
    if review == TEXT_REVIEW:
        return _review_step(row, review, people, forward=False)
    if review:
        return bind_people(
            "SELECT * FROM pictures "
            "WHERE show = 0 and timestamp > ? {people} "
            "ORDER by timestamp ASC limit 1;", (row["timestamp"],), people)
    return bind_people(
        "SELECT * FROM pictures "
        "WHERE lastShownTS < ? {people} "
        "ORDER by lastShownTS DESC limit 1;", (row["lastShownTS"],), people)


def next_picture(row, review, people):
    """Build forward navigation for the selected mode."""
    if review == TEXT_REVIEW:
        return _review_step(row, review, people, forward=True)
    if review:
        return bind_people(
            "SELECT * FROM pictures "
            "WHERE show = 0 and timestamp < ? {people} "
            "ORDER by timestamp DESC limit 1;", (row["timestamp"],), people)
    return bind_people(
        "SELECT * FROM pictures "
        "WHERE lastShownTS > ? {people} "
        "ORDER by lastShownTS ASC limit 1;", (row["lastShownTS"],), people)


def home(review, people):
    """Build the first-picture query for the selected mode."""
    if review == TEXT_REVIEW:
        return _review_endpoint(review, people, first=True)
    if review:
        return bind_people(
            "select * from pictures "
            "where show = 0 {people} "
            "order by timestamp desc limit 1;", (), people)
    return bind_people(
        "select * from pictures "
        "where lastShownTS is not null {people} "
        "order by lastShownTS desc limit 1;", (), people)


def end(review, people):
    """Build the review endpoint or bounded history query."""
    if review == TEXT_REVIEW:
        return _review_endpoint(review, people, first=False)
    if review:
        return bind_people(
            "select * from pictures where show = 0 {people} order by timestamp asc limit 1;", (), people)
    return bind_people(
        "select * from pictures "
        "where lastShownTS is not null {people} "
        "order by lastShownTS desc limit 99;", (), people)
