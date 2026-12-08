"""MySQL PREPARE transport: statement and values have separate encodings.

SQL text itself is a variable, so embedded quoted literals never break PREPARE.
None is SQL NULL; the literal string 'None' remains an ordinary bound string.
"""
import math


def _expression(value):
    if value is None:
        return 'NULL'
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and math.isfinite(value):
        return repr(value)
    if isinstance(value, bytes):
        return '0x' + value.hex() if value else "''"
    if isinstance(value, str):
        return 'CONVERT(0x' + value.encode('utf-8').hex() + ' USING utf8mb4)' if value else "''"
    raise ValueError('unsupported SQL parameter type')


def bind(statement, parameters=()):
    """One constant prepared statement; values never become SQL source text."""
    if not isinstance(statement, str) or not statement.strip():
        raise ValueError('a SQL statement is required')
    parameters = tuple(parameters)
    lines = ['SET @parallax_sql = ' + _expression(statement) + ';']
    lines += [f'SET @parallax_arg_{i} = {_expression(value)};' for i,value in enumerate(parameters)]
    names = ','.join('@parallax_arg_' + str(i) for i in range(len(parameters)))
    lines += ['PREPARE parallax_stmt FROM @parallax_sql;',
              'EXECUTE parallax_stmt' + (' USING ' + names if names else '') + ';',
              'DEALLOCATE PREPARE parallax_stmt;']
    return '\n'.join(lines)
