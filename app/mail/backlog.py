from dataclasses import dataclass


@dataclass(frozen=True)
class DeliveryWorkItem:
    sequence: int
    receipt: str
    request: str
    reader: str
    status: str
    attempts: int


def list_pending_deliveries(connection):
    rows = connection.execute(
        '''SELECT e.sequence, e.receipt, e.request, e.reader,
                  COALESCE(d.status, 'pending_delivery') AS status, COALESCE(d.attempts, 0) AS attempts
           FROM envelopes AS e LEFT JOIN delivery_progress AS d USING (receipt)
           WHERE d.status IS NULL OR d.status = 'retryable'
           ORDER BY e.sequence'''
    )
    return [DeliveryWorkItem(**dict(row)) for row in rows]
