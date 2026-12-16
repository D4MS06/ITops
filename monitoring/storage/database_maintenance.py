"""Read-only MariaDB snapshot for the administration audit."""
import pymysql


def inspect_database(manager, audit):
    with manager._connect() as connection:
        try:
            with connection.cursor() as cursor:
                cursor.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY")
                cursor.execute("""
                    SELECT t.TABLE_NAME, COALESCE(t.DATA_LENGTH,0), COALESCE(t.INDEX_LENGTH,0),
                           EXISTS(SELECT 1 FROM information_schema.STATISTICS s
                               WHERE s.TABLE_SCHEMA=t.TABLE_SCHEMA AND s.TABLE_NAME=t.TABLE_NAME
                               AND s.INDEX_NAME='PRIMARY')
                    FROM information_schema.TABLES t
                    WHERE t.TABLE_SCHEMA=DATABASE() AND t.TABLE_TYPE='BASE TABLE'
                    ORDER BY 2 DESC, 1
                """)
                audit.tables(cursor.fetchall())
                cursor.execute("""
                    SELECT TABLE_NAME, INDEX_NAME, COLUMN_NAME, SUB_PART, COLLATION
                    FROM information_schema.STATISTICS
                    WHERE TABLE_SCHEMA=DATABASE() AND NON_UNIQUE=1 AND INDEX_TYPE='BTREE'
                    ORDER BY TABLE_NAME, INDEX_NAME, SEQ_IN_INDEX
                """)
                audit.indexes(cursor.fetchall())
                cursor.execute("SELECT code, label FROM custom_services ORDER BY code")
                modules = dict(cursor.fetchall())
                cursor.execute("""
                    SELECT service_code, field_key, label, field_kind, required, unique_value
                    FROM custom_service_fields ORDER BY service_code, sort_order, id
                """)
                audit.schema(modules, cursor.fetchall())
                cursor.execute("""
                    SELECT COUNT(*) FROM custom_service_record_history h
                    LEFT JOIN custom_service_records r ON r.id=h.record_id AND r.service_code=h.service_code
                    WHERE r.id IS NULL
                """)
                audit.history(cursor.fetchone()[0])
                cursor.execute("""
                    SELECT d.source_service_code, d.target_service_code, COUNT(*),
                           SUM(a.id IS NULL), SUM(b.id IS NULL), SUM(a.id IS NULL OR b.id IS NULL)
                    FROM custom_service_relation_links l
                    LEFT JOIN custom_service_relations d ON d.id=l.relation_id
                    LEFT JOIN custom_service_records a ON a.id=l.source_record_id AND a.service_code=d.source_service_code
                    LEFT JOIN custom_service_records b ON b.id=l.target_record_id AND b.service_code=d.target_service_code
                    GROUP BY d.source_service_code, d.target_service_code
                """)
                audit.relations(cursor.fetchall(), manager.relation_system_entity_target_kind)
                cursor.execute("""
                    SELECT COUNT(*) FROM custom_service_record_index i
                    LEFT JOIN custom_service_records r ON r.id=i.record_id
                    WHERE r.id IS NULL
                """)
                audit.orphan_indexes(cursor.fetchone()[0])
            # Stream payloads without materialising all inventories, children or histories.
            with connection.cursor(pymysql.cursors.SSCursor) as cursor:
                cursor.execute("""
                    SELECT r.service_code, r.payload_json, i.service_code
                    FROM custom_service_records r
                    LEFT JOIN custom_service_record_index i ON i.record_id=r.id
                    WHERE COALESCE(r.sync_status,'active') <> 'trashed'
                    ORDER BY r.service_code, r.id
                """)
                audit.records(cursor)
        finally:
            connection.rollback()


# Only the fixed queries below can be selected by a maintenance action.
def orphan_links(manager, connection, source, target, *, lock=False):
    external = manager.relation_system_entity_target_kind
    if not source or not target or (external(source) and external(target)):
        return []
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT l.id, l.relation_id, l.source_record_id, l.target_record_id, l.updated_at,
                   a.service_code, b.service_code, d.required, d.track_history, d.is_active
            FROM custom_service_relation_links l
            JOIN custom_service_relations d ON d.id=l.relation_id
            LEFT JOIN custom_service_records a ON a.id=l.source_record_id
            LEFT JOIN custom_service_records b ON b.id=l.target_record_id
            WHERE BINARY d.source_service_code=%s AND BINARY d.target_service_code=%s
              AND ((%s AND (a.id IS NULL OR a.service_code<>d.source_service_code))
                OR (%s AND (b.id IS NULL OR b.service_code<>d.target_service_code)))
            ORDER BY l.id
        """ + (" FOR UPDATE" if lock else ""), (source, target, not external(source), not external(target)))
        rows = cursor.fetchall()
        result = []
        for link, relation, left, right, updated, a, b, required, tracked, active in rows:
            missing = []
            protected = not active or required or tracked
            for code, actual in ((source, a), (target, b)):
                if not external(code) and actual != code:
                    missing.append(code)
                    protected |= actual is not None
            if not protected:
                protected = manager._custom_service_relation_link_is_active_directory_agent_email(
                    cursor, source_service=source, target_service=target,
                    source_record_id=left, target_record_id=right)
            result.append(dict(id=link, relation=relation, left=left, right=right, updated=updated,
                               missing=missing, protected=bool(protected)))
        return result


def remove_link_orphans(connection, rows):
    with connection.cursor() as cursor:
        cursor.executemany("""
            DELETE FROM custom_service_relation_links
            WHERE id=%s AND relation_id=%s AND source_record_id=%s AND target_record_id=%s
        """, [(r["id"], r["relation"], r["left"], r["right"]) for r in rows])
        if cursor.rowcount != len(rows):
            raise ValueError("Les liens ont changé. Relancez l’audit.")


def index_orphans(connection, *, lock=False):
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT i.record_id, i.service_code, i.indexed_at, i.label_value, i.search_blob
            FROM custom_service_record_index i
            LEFT JOIN custom_service_records r ON r.id=i.record_id
            WHERE r.id IS NULL ORDER BY i.record_id
        """ + (" FOR UPDATE" if lock else ""))
        return cursor.fetchall()


def remove_index_orphans(connection, rows):
    with connection.cursor() as cursor:
        cursor.executemany("""
            DELETE FROM custom_service_record_index
            WHERE record_id=%s AND NOT EXISTS (SELECT 1 FROM custom_service_records WHERE id=%s)
        """, [(row[0], row[0]) for row in rows])
        if cursor.rowcount != len(rows):
            raise ValueError("L’index a changé. Relancez l’audit.")


def maintenance_rows(manager, code, *, lock=False):
    suffix = " FOR UPDATE" if lock else ""
    with manager._connect() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT treeview_config FROM custom_services WHERE code=%s" + suffix, (code,))
        config = cursor.fetchone()
        if not config:
            raise ValueError("Module introuvable.")
        cursor.execute("""SELECT field_key, field_kind FROM custom_service_fields
                          WHERE service_code=%s ORDER BY field_key""" + suffix, (code,))
        fields = dict(cursor.fetchall())
        cursor.execute("""SELECT r.id, r.payload_json, r.updated_at, r.sync_source_kind, i.service_code
                          FROM custom_service_records r
                          LEFT JOIN custom_service_record_index i ON i.record_id=r.id
                          WHERE r.service_code=%s AND COALESCE(r.sync_status,'active') <> 'trashed'
                          ORDER BY r.id""" + suffix, (code,))
        return fields, config[0], cursor.fetchall()


def duplicate_inputs(manager, code, *, lock=False):
    fields, config, rows = maintenance_rows(manager, code, lock=lock)
    suffix = " FOR UPDATE" if lock else ""
    with manager._connect() as connection, connection.cursor() as cursor:
        cursor.execute("SELECT credentials_enabled FROM custom_services WHERE code=%s" + suffix, (code,))
        protected = bool(cursor.fetchone()[0]) or manager.is_system_custom_service_code(code)
        cursor.execute("""SELECT field_key FROM custom_service_fields
                          WHERE service_code=%s AND unique_value=1 ORDER BY field_key""" + suffix, (code,))
        unique = [r[0] for r in cursor.fetchall()]
        cursor.execute("""
            SELECT r.id, r.created_at,
                EXISTS(SELECT 1 FROM custom_service_record_history h WHERE h.record_id=r.id{lock})
             OR EXISTS(SELECT 1 FROM custom_service_children c WHERE c.record_id=r.id{lock})
             OR EXISTS(SELECT 1 FROM provider_requests p WHERE p.record_id=BINARY r.id{lock})
             OR EXISTS(SELECT 1 FROM custom_service_reminder_tasks t WHERE t.source_record_id=r.id{lock})
             OR EXISTS(SELECT 1 FROM notification_tasks n WHERE n.source_record_id=r.id{lock})
             OR EXISTS(SELECT 1 FROM custom_service_relation_links l WHERE l.source_record_id=r.id{lock})
             OR EXISTS(SELECT 1 FROM custom_service_relation_links l WHERE l.target_record_id=r.id{lock})
            FROM custom_service_records r WHERE r.service_code=%s
              AND COALESCE(r.sync_status,'active') <> 'trashed'
            ORDER BY r.id{lock}
        """.format(lock=suffix), (code,))
        metadata = {key: (str(created), bool(dependent)) for key, created, dependent in cursor.fetchall()}
    return fields, config, rows, unique, protected, metadata


def trash_duplicate(store, code, record_id, keeper):
    with store._connect() as connection, connection.cursor() as cursor:
        store.require_no_sending_record_reminder(module_code=code, record_id=record_id, cursor=cursor)
        cursor.execute("""
            UPDATE custom_service_records SET sync_status='trashed', trashed_at=UTC_TIMESTAMP(),
                trash_reason=%s, updated_at=UTC_TIMESTAMP()
            WHERE service_code=%s AND id=%s AND sync_source_kind='' AND sync_status='active'
        """, ("Doublon de " + keeper, code, record_id))
        if cursor.rowcount != 1:
            raise ValueError("La fiche a changé. Relancez l’audit.")


def remove_legacy_value(store, code, record_id, key):
    # The caller has locked and checked this row. Keep every other JSON member
    # (including values with non-string types) and all sync/history metadata.
    with store._connect() as connection, connection.cursor() as cursor:
        store.require_no_sending_record_reminder(module_code=code, record_id=record_id, cursor=cursor)
        cursor.execute("""
            UPDATE custom_service_records SET payload_json=JSON_REMOVE(payload_json, %s), updated_at=UTC_TIMESTAMP()
            WHERE id=%s AND service_code=%s
        """, ("$." + key, record_id, code))
        if cursor.rowcount != 1:
            raise ValueError("La fiche a changé. Relancez l’audit.")
