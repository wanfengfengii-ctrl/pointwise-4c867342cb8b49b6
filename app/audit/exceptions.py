from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class UnresolvedItem:
    request: str
    reader: str
    reason: str
    receipt: str | None = None

    def document(self):
        item = asdict(self)
        if self.receipt is None:
            del item['receipt']
        return item


def list_unresolved_items(reconciled):
    return [UnresolvedItem(item.request, item.reader, item.state, item.dispatch.get('receipt'))
            for item in reconciled if item.state not in ('no_sections', 'delivered')]
