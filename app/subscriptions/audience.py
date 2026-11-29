from app.subscriptions.readers import get_reader
from app.subscriptions.topics import active_topics


def eligible_topics_for(connection, reader):
    get_reader(connection, reader)
    return active_topics(connection, reader)
