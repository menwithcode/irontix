from werkzeug.routing import BaseConverter


class UuidStrConverter(BaseConverter):
    regex = (r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
             r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


from werkzeug.exceptions import NotFound
from werkzeug.routing import IntegerConverter

DB_INT_MAX = 2147483647


class DbIntConverter(IntegerConverter):
    """An id in a web address: 1 to 2,147,483,647 (the largest the database field holds). Anything else is a plain 404
    for every method, instead of a database overflow (500) or a confusing 405."""

    def to_python(self, value):
        n = int(value)
        if not 1 <= n <= DB_INT_MAX:
            raise NotFound()
        return n
