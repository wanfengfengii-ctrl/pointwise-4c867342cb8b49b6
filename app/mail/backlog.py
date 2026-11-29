from dataclasses import dataclass


@dataclass(frozen=True)
class DeliveryWorkItem:
    sequence: int
    receipt: str
    request: str | None
    bundle: str | None
    reader: str
    status: str
    attempts: int

    def document(self):
        item = {'sequence': self.sequence, 'receipt': self.receipt, 'request': self.request,
                'reader': self.reader, 'status': self.status, 'attempts': self.attempts}
        if self.bundle is not None:
            item['bundle'] = self.bundle
        return item


def list_pending_deliveries(connection):
    rows = connection.execute(
        '''SELECT l.sequence, l.receipt, l.request, l.bundle, l.reader,
                  COALESCE(d.status, 'pending_delivery') AS status, COALESCE(d.attempts, 0) AS attempts
           FROM letters AS l LEFT JOIN delivery_progress AS d USING (receipt)
           WHERE d.status IS NULL OR d.status = 'retryable'
           ORDER BY l.sequence'''
    )
    return [DeliveryWorkItem(**dict(row)) for row in rows]
