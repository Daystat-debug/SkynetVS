"""Source-only controls. The benchmark never imports or runs this module."""


def scale(value):
    return abs(int(value))


def collision(value):
    magnitude = scale(value)
    return magnitude % 10


def chain(value):
    first = value + 1
    second = first * 2
    third = second - 3
    return third % 7


def repeated(left, right):
    return scale(left) + scale(right)


def missing(value):
    item = external(value)
    return item + 1


def nested(flag, waiting):
    if flag:
        while waiting:
            tick()
    if flag:
        return 2


def forwarded(value):
    return scale(value)


def both(left, right):
    return forwarded(left) + forwarded(right)
