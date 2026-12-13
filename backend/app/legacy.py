"""Anti-corruption layer for the on-premise Java/SOAP payroll server."""
from xml.sax.saxutils import escape  # only escapes our output, parses nothing # nosec B406

NS = "http://legacy.example.com/payroll"


def envelope(rows: list[dict]) -> str:
    items = "".join(
        "<pay:Item>" + "".join(f"<pay:{k}>{escape(str(v))}</pay:{k}>" for k, v in row.items()) + "</pay:Item>"
        for row in rows)
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:pay="{NS}">'
            f"<soapenv:Body><pay:SubmitPayrollBatch>{items}</pay:SubmitPayrollBatch></soapenv:Body>"
            "</soapenv:Envelope>")
