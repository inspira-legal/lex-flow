from typing import Any, Optional, Union
import time
from .runtime import Runtime
from .ast import Expression, Literal, Call, Opcode, Variable
from .opcodes import OpcodeRegistry
from .metrics import ExecutionMetrics, NullMetrics

# ruff: noqa


class Evaluator:
    """Evaluate expressions to values."""

    def __init__(
        self, runtime: Runtime, metrics: Union[ExecutionMetrics, NullMetrics] = None
    ):
        from .workflows import WorkflowManager

        self.rt = runtime
        self.metrics = metrics if metrics is not None else NullMetrics()
        self.opcodes: OpcodeRegistry  # Set by the Engine to avoid circular dependency
        self.workflows: (
            WorkflowManager  # Set by the Engine to avoid circular dependency
        )

    async def eval(self, expr: Expression) -> Any:
        """Evaluate expression using pattern matching."""
        if type(expr) is Opcode and isinstance(self.metrics, NullMetrics):
            # The hot path of every loop: nothing to time, so go straight to the call
            arg_vals, kwarg_vals = await self.eval_arguments(expr.args, expr.kwargs)
            return await self.opcodes.call(expr.name, arg_vals, kwarg_vals)

        start_time = time.perf_counter()
        expr_type = type(expr).__name__

        try:
            match expr:
                case Literal(value=v):
                    return v

                case Variable(name=n):
                    return self.rt.scope[n]

                case Call(name=n, args=args, kwargs=kwargs):
                    arg_vals, kwarg_vals = await self.eval_arguments(args, kwargs)
                    # Workflow calls are measured separately in WorkflowManager
                    return await self.workflows.call(n, arg_vals, kwarg_vals)

                case Opcode(name=n, args=args, kwargs=kwargs):
                    arg_vals, kwarg_vals = await self.eval_arguments(args, kwargs)
                    # Measure opcode execution separately
                    opcode_start = time.perf_counter()
                    result = await self.opcodes.call(n, arg_vals, kwarg_vals)
                    opcode_duration = time.perf_counter() - opcode_start
                    self.metrics.record("opcode", n, opcode_duration)
                    return result
        finally:
            duration = time.perf_counter() - start_time
            self.metrics.record("expression", expr_type, duration)

    async def eval_arguments(
        self, args: list[Expression], kwargs: Optional[dict[str, Expression]] = None
    ) -> tuple[list[Any], dict[str, Any]]:
        """Evaluate a call's arguments in order, positional ones first."""
        kwargs = kwargs or {}
        if not isinstance(self.metrics, NullMetrics):
            # Metrics count every expression, plain values included
            return (
                [await self.eval(a) for a in args],
                {k: await self.eval(v) for k, v in kwargs.items()},
            )

        # Plain values are read in place, without a coroutine each
        arg_vals = [
            a.value
            if type(a) is Literal
            else self.rt.scope[a.name]
            if type(a) is Variable
            else await self.eval(a)
            for a in args
        ]
        kwarg_vals = {
            k: v.value
            if type(v) is Literal
            else self.rt.scope[v.name]
            if type(v) is Variable
            else await self.eval(v)
            for k, v in kwargs.items()
        }
        return arg_vals, kwarg_vals
