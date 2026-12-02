from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = "Read-only MariaDB collation integrity verification."

    def handle(self, *args, **options):

        if connection.vendor != "mysql":
            raise CommandError("MariaDB/MySQL database required.")

        expected = "utf8mb4_unicode_ci"
        errors = []

        with connection.cursor() as cursor:

            cursor.execute(
                "SELECT DATABASE(), "
                "@@character_set_database, "
                "@@collation_database, VERSION()"
            )

            database, charset, collation, version = cursor.fetchone()

            self.stdout.write(f"Database: {database}")
            self.stdout.write(f"Server version: {version}")
            self.stdout.write(f"Database charset: {charset}")
            self.stdout.write(f"Database collation: {collation}")

            if charset != "utf8mb4" or collation != expected:
                errors.append("DATABASE_DEFAULT_COLLATION_MISMATCH")

            cursor.execute(
                "SELECT TABLE_NAME, TABLE_COLLATION "
                "FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = DATABASE() "
                "AND TABLE_TYPE = 'BASE TABLE' "
                "ORDER BY TABLE_NAME"
            )

            tables = cursor.fetchall()

            if not tables:
                errors.append("NO_DATABASE_TABLES_FOUND")

            invalid_tables = [
                (table, value)
                for table, value in tables
                if value != expected
            ]

            cursor.execute(
                "SELECT TABLE_NAME, COLUMN_NAME, "
                "CHARACTER_SET_NAME, COLLATION_NAME, DATA_TYPE "
                "FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() "
                "AND COLLATION_NAME IS NOT NULL "
                "ORDER BY TABLE_NAME, ORDINAL_POSITION"
            )

            columns = cursor.fetchall()

            unicode_columns = []
            binary_columns = []
            invalid_columns = []

            for table, column, charset, value, data_type in columns:

                item = (
                    table, column, charset, value, data_type
                )

                if charset != "utf8mb4":
                    invalid_columns.append(item)

                elif value == expected:
                    unicode_columns.append(item)

                elif value == "utf8mb4_bin":
                    binary_columns.append(item)

                else:
                    invalid_columns.append(item)

            self.stdout.write(
                f"Total base tables: {len(tables)}"
            )

            self.stdout.write(
                f"Total collated columns: {len(columns)}"
            )

            self.stdout.write(
                f"Unicode columns: {len(unicode_columns)}"
            )

            self.stdout.write(
                f"Binary columns: {len(binary_columns)}"
            )

            self.stdout.write(
                f"Invalid tables: {len(invalid_tables)}"
            )

            self.stdout.write(
                f"Invalid columns: {len(invalid_columns)}"
            )

            for item in invalid_tables:
                self.stdout.write(
                    f"TABLE_MISMATCH: {item}"
                )

            for item in invalid_columns:
                self.stdout.write(
                    f"COLUMN_MISMATCH: {item}"
                )

            for item in binary_columns:
                self.stdout.write(
                    f"BINARY_COLUMN_REVIEW: {item}"
                )

            if invalid_tables:
                errors.append("TABLE_COLLATION_MISMATCH")

            if invalid_columns:
                errors.append("COLUMN_COLLATION_MISMATCH")

        self.stdout.write("DATABASE WRITES: NO")

        if errors:
            raise CommandError(
                "COLLATION INTEGRITY FAILED: "
                + ", ".join(errors)
            )

        self.stdout.write(
            self.style.SUCCESS(
                "COLLATION INTEGRITY: PASS"
            )
        )
