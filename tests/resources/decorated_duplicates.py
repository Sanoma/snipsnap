@traced
def a(xs):
    out = []
    for x in xs:
        out.append(x * 2)
    return out


@traced
def b(xs):
    out = []
    for x in xs:
        out.append(x * 2)
    return out
