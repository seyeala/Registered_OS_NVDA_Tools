"""Working out the value of a tree."""

from .names import Error


def is_number(value):
    return isinstance(value, (int, float))


def work_out(tree, value_of):
    """The value of a tree; value_of gives the value of a cell."""
    if tree[0] == "value":
        return tree[1]
    if tree[0] == "cell":
        return value_of(tree[1])
    if tree[0] == "operator":
        return operate(tree[1], work_out(tree[2], value_of), work_out(tree[3], value_of))
    return call(tree[1], tree[2], value_of)


def operate(sign, left, right):
    for one in (left, right):
        if isinstance(one, Error):
            return one
    if sign == "&":
        return written(left) + written(right)
    left, right = (0 if one is None else one for one in (left, right))
    if not is_number(left) or not is_number(right):
        return Error("#VALUE!")
    if sign == "+":
        return left + right
    if sign == "-":
        return left - right
    if sign == "*":
        return left * right
    return left / right if right else Error("#DIV/0!")


def written(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value)


def call(name, arguments, value_of):
    numbers = []
    fault = None
    for argument in arguments:
        if argument[0] == "range":
            values = [value_of(cell) for cell in argument[1]]
            for value in values:
                if isinstance(value, Error):
                    return value
            numbers += [value for value in values if is_number(value)]
            continue
        value = work_out(argument, value_of)
        if isinstance(value, Error):
            return value
        if value is None:
            value = 0
        if not is_number(value):
            fault = Error("#VALUE!")  # unless an argument after it has an error itself
            continue
        numbers.append(value)
    if fault:
        return fault
    if name == "SUM":
        return sum(numbers)
    if name == "COUNT":
        return len(numbers)
    return (min if name == "MIN" else max)(numbers, default=0)
