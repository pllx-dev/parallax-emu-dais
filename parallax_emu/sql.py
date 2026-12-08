"""SQL with bound values for the mysql command line: a constant prepared statement plus separately bound parameters,
so a value is never interpolated into SQL."""


def prepared(sql, values):
    """Constant prepared statement plus separate bound parameters; never interpolate SQL values."""
    def expression(value):
        data = str(value).encode().hex()
        return f'CONVERT(0x{data} USING utf8mb4)' if data else "''"
    bound = [f'SET @receipt_{i} = {expression(v)};' for i, v in enumerate(values)]
    params = ','.join(f'@receipt_{i}' for i in range(len(values)))
    return '\n'.join(bound + [f"PREPARE receipt_stmt FROM '{sql}';", f'EXECUTE receipt_stmt USING {params};',
                              'DEALLOCATE PREPARE receipt_stmt;'])
