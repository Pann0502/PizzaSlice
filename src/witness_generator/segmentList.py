from c_parser.visitor import *

class SegmentList:
    def __init__(self):
        self.segments = []
        self.variables = {}

    def add_segment(self, segment):
        self.segments.append(segment)

    def to_dict(self):
        return [s.to_dict() for s in self.segments]

    def copy(self):
        other = SegmentList()
        other.segments = list(self.segments)
        other.variables = dict(self.variables)
        return other

    @staticmethod
    def _is_final(segment):
        return any(w.type_ == type.target for w in segment.waypoints)