"""The short paths of the interpreter answer exactly as the general ones."""

import inspect
from itertools import combinations

import pytest

from lexflow import Engine, Parser
from lexflow.ast import Literal, Opcode, Variable
from lexflow.evaluator import Evaluator
from lexflow.opcodes import OpcodeRegistry
from lexflow.opcodes.opcodes import argument_binder, bind_arguments

pytestmark = pytest.mark.asyncio


async def _none():
    pass


async def _required(a, b):
    pass


async def _optional(a, b=2, c=3):
    pass


async def _keyword_only(a, *, b, c=3):
    pass


async def _variadic(*values):
    pass


def _outcome(bind, *args):
    try:
        return bind(*args)
    except ValueError as error:
        return str(error)


@pytest.mark.parametrize(
    "func", [_none, _required, _optional, _keyword_only, _variadic]
)
async def test_the_binder_agrees_with_bind_arguments_on_every_call_shape(func):
    sig = inspect.signature(func)
    bind = argument_binder("op", sig)
    names = ["a", "b", "c", "unknown"]

    for count in range(5):
        args = list(range(count))
        assert _outcome(bind, args) == _outcome(bind_arguments, "op", sig, args)
        for size in range(len(names) + 1):
            for chosen in combinations(names, size):
                kwargs = dict.fromkeys(chosen, "k")
                expected = _outcome(bind_arguments, "op", sig, args, kwargs)
                assert _outcome(bind, args, kwargs) == expected


async def test_the_binder_hands_out_its_own_containers():
    args, kwargs = [1], {"b": 2}

    bound_args, bound_kwargs = argument_binder("op", inspect.signature(_optional))(
        args, kwargs
    )

    assert bound_args is not args
    assert bound_kwargs is not kwargs


def _engine(metrics=False):
    program = Parser().parse_dict(
        {
            "workflows": [
                {
                    "name": "main",
                    "interface": {"inputs": [], "outputs": []},
                    "variables": {"x": 1},
                    "nodes": {"start": {"opcode": "workflow_start", "next": None}},
                }
            ]
        }
    )
    registry = OpcodeRegistry()
    engine = Engine(program, opcodes=registry, metrics=metrics)

    @registry.register()
    async def set_x(value):
        engine.runtime.scope["x"] = value
        return value

    @registry.register()
    async def collect(a, b, c=None):
        return [a, b, c]

    return engine


@pytest.mark.parametrize("metrics", [False, True])
async def test_arguments_are_evaluated_in_order(metrics):
    x = Variable(name="x")
    call = Opcode(
        name="collect",
        args=[x, Opcode(name="set_x", args=[Literal(value=5)])],
        kwargs={"c": x},
    )

    assert await _engine(metrics).evaluator.eval(call) == [1, 5, 5]


@pytest.mark.parametrize("metrics", [False, True])
async def test_an_undefined_variable_is_named_in_the_error(metrics):
    call = Opcode(name="set_x", args=[Variable(name="nope")])

    with pytest.raises(KeyError, match="Undefined variable: nope"):
        await _engine(metrics).evaluator.eval(call)


async def test_metrics_still_count_plain_values():
    engine = _engine(metrics=True)
    call = Opcode(name="collect", args=[Literal(value=1), Variable(name="x")])

    await engine.evaluator.eval(call)

    counted = engine.metrics.get_aggregated("expression")
    assert {name: entry.count for name, entry in counted.items()} == {
        "Literal": 1,
        "Variable": 1,
        "Opcode": 1,
    }
    assert engine.metrics.get_aggregated("opcode")["collect"].count == 1


async def test_plain_values_cost_no_evaluation_of_their_own(monkeypatch):
    evaluated = []
    original = Evaluator.eval

    async def counting(self, expr):
        evaluated.append(type(expr).__name__)
        return await original(self, expr)

    monkeypatch.setattr(Evaluator, "eval", counting)
    call = Opcode(name="collect", args=[Literal(value=1), Variable(name="x")])

    await _engine().evaluator.eval(call)

    assert evaluated == ["Opcode"]
