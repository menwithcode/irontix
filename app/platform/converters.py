from werkzeug.routing import BaseConverter


class UuidStrConverter(BaseConverter):
    regex = (r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
             r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
