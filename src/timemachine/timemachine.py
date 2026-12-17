import threading
from datetime import datetime, timedelta
from pathlib import Path

from errbot import BotPlugin, botcmd
from whoosh.fields import DATETIME, ID, TEXT, Schema
from whoosh.index import create_in, exists_in, open_dir
from whoosh.qparser import QueryParser
from whoosh.query import DateRange

SUBDIR = "timemachine_index"
ONE_DAY = timedelta(days=1)
ONE_HOUR = timedelta(hours=1)
FIVE_MINUTES = timedelta(minutes=5)


def _extract_identity_parts(identity) -> tuple[str, str, str]:
    """Extract (node, domain, resource) from an Errbot identifier across backends."""
    if identity is None:
        return "", "", ""
    if hasattr(identity, "node") and hasattr(identity, "domain") and hasattr(identity, "resource"):
        return (
            identity.node or "",
            identity.domain or "",
            identity.resource or "",
        )

    raw = getattr(identity, "person", None) or str(identity)
    resource = getattr(identity, "client", None) or ""
    if "/" in raw and not resource:
        raw, resource = raw.split("/", 1)
    if "@" in raw and not raw.startswith("@"):
        node, domain = raw.split("@", 1)
    else:
        node = getattr(identity, "nick", None) or raw
        domain = ""
    return node, domain, resource


class TimeMachine(BotPlugin):
    """This is a plugin recording your chat history in a Whoosh index."""

    def activate(self):
        self._write_lock = threading.Lock()
        folder = Path(self.bot_config.BOT_DATA_DIR) / SUBDIR
        folder.mkdir(parents=True, exist_ok=True)
        index_dir = str(folder)
        if exists_in(index_dir):
            self.log.debug("Loading the index from %s", index_dir)
            self.ix = open_dir(index_dir)
        else:
            schema = Schema(
                ts=DATETIME(stored=True),
                from_node=ID(stored=True),
                from_domain=ID(stored=True),
                from_resource=ID(stored=True),
                to_node=ID(stored=True),
                to_domain=ID(stored=True),
                to_resource=ID(stored=True),
                body=TEXT(stored=True),
            )
            self.log.debug("Created a new index in %s", index_dir)
            self.ix = create_in(index_dir, schema)
        # body as the default field, can be overridden by the query itself
        self.parser = QueryParser("body", self.ix.schema)
        super().activate()

    def deactivate(self):
        super().deactivate()
        lock = getattr(self, "_write_lock", None)
        if lock is not None:
            with lock:
                if getattr(self, "ix", None) is not None:
                    self.ix.close()
                    self.ix = None
        elif getattr(self, "ix", None) is not None:
            self.ix.close()
            self.ix = None

    def search(self, q):
        with self.ix.searcher() as searcher:
            result = [dict(hit) for hit in searcher.search(q, limit=100)]
        return sorted(result, key=lambda d: d["ts"])

    @botcmd(template="query_results")
    def q(self, mess, args):
        """Query the timemachine with a lucene query. Type !help q for examples.

         !q ts:20120826                         # returns all the messages of 2012-08-26
         !q ts:[20120826 TO 20120827]           # returns all the messages between 2012-08-26 and 2012-08-27
         !q blah                                # returns all the messages with the body "blah"
         !q blah AND ts:[20120826 TO 20120827]  # combinations of the above

         The fields you can query on are: 'ts' as DATETIME, 'body' as TEXT, 'from_node' as ID,
         'from_domain' as ID, 'from_resource' as ID, 'to_node' as ID, 'to_domain' as ID,
         'to_resource' as ID.

        The bot tells you explicitly what it understood from your query at the top of the results.
        """
        q = self.parser.parse(args)
        return {"query": q, "results": self.search(q)}

    @botcmd(template="query_results")
    def lastday(self, mess, args):
        """Return what was said within the last 24 hours."""
        now = datetime.now()
        q = DateRange("ts", now - ONE_DAY, now)
        return {"query": q, "results": self.search(q)}

    @botcmd(template="query_results")
    def lasthour(self, mess, args):
        """Return what was said within the last hour."""
        now = datetime.now()
        q = DateRange("ts", now - ONE_HOUR, now)
        return {"query": q, "results": self.search(q)}

    @botcmd(template="query_results")
    def justnow(self, mess, args):
        """Return what was just said within the last 5 minutes."""
        now = datetime.now()
        q = DateRange("ts", now - FIVE_MINUTES, now)
        return {"query": q, "results": self.search(q)}

    def callback_message(self, mess):
        body = mess.body
        if not body:
            return

        from_identity = mess.frm
        to_identity = mess.to
        from_node, from_domain, from_resource = _extract_identity_parts(from_identity)
        to_node, to_domain, to_resource = _extract_identity_parts(to_identity)
        self.log.debug("Index message from %s to %s [%s]", from_identity, to_identity, body)
        with self._write_lock:
            if getattr(self, "ix", None) is None:
                return
            with self.ix.writer(timeout=5.0) as writer:
                writer.add_document(
                    ts=datetime.now(),
                    from_node=from_node,
                    from_domain=from_domain,
                    from_resource=from_resource,
                    to_node=to_node,
                    to_domain=to_domain,
                    to_resource=to_resource,
                    body=body,
                )
