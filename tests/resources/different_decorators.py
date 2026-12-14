@traced
def a(xs):
    out = []
    for x in xs:
        out.append(x * 2)
    return out


@retried(3)
def b(xs):
    out = []
    for x in xs:
        out.append(x * 2)
    return out


def c(xs):
    out = []
    for x in xs:
        out.append(x * 2)
    return out
