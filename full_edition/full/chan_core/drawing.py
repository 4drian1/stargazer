from .structure import Drawing, exact_side, included, pen_status

class CausalDrawing(Drawing):
    def __init__(self):
        super().__init__()
        self.branches = None

    def push(self, bar):
        if self.branches is None:
            if self.direction is not None or not self.units or not included(self.units[-1],bar):
                return dict(super().push(bar),initial_containment_pending=False)
            self.branches = [Drawing(),Drawing()]
            for branch,direction in zip(self.branches,(True,False)):
                branch.units = [dict(self.units[0])]
                branch.last_at = self.last_at
                branch.direction = direction
        for branch in self.branches:
            branch.push(bar)
        rising,falling = self.branches
        self.last_at = bar['ts']
        self.leading_unresolved += 1
        # Two identical adjacent normalized units establish the same direction
        # for all subsequent merges. Discard marks from the ambiguous part.
        if len(rising.units)>=2 and rising.units[-2:]==falling.units[-2:]:
            self.units = rising.units[-2:]
            self.direction = rising.direction
            self.branches = None
        return dict(as_of=self.last_at,initial_containment_pending=self.branches is not None,
                    confirmed_fractal=None,candidate_fractal=None,pen_decision=None,last_settled_pen=None,
                    chain=self.chain)
