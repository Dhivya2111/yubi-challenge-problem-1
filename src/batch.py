"""Prepared, bucketed float64 pricing for portfolios of heterogeneous bonds."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

import numpy as np
from numpy.typing import NDArray

from .models import InputError, PreparedBond, calculation
from .pricing import _discount_base

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.intp]
MAX_WORK_CELLS = 262_144
# Both exp(700) and exp(-700) are normal float64 values.
_SAFE_DISCOUNT_EXPONENT = 700.0


class BatchRangeError(ValueError):
    """Use Decimal for rows outside the float64 kernel range."""


@dataclass(frozen=True, slots=True)
class BatchPrices:
    dirty_price: FloatArray
    clean_price: FloatArray
    accrued_interest: FloatArray


@dataclass(frozen=True, slots=True)
class _Block:
    indexes: IntArray
    amounts: FloatArray
    periods: FloatArray


@dataclass(frozen=True, slots=True)
class BatchPricer:
    """Pack once per settlement snapshot; subsequent price calls use local scratch."""

    _bonds: tuple[PreparedBond, ...]
    _blocks: tuple[_Block, ...]
    _frequencies: FloatArray
    _accrued: FloatArray

    @classmethod
    def pack(cls, prepared: Sequence[PreparedBond]) -> "BatchPricer":
        bonds = tuple(prepared)
        buckets = defaultdict(list)
        for index, bond in enumerate(bonds):
            width = 1 << (len(bond.amounts) - 1).bit_length()
            buckets[width].append(index)

        blocks = []
        for width, indexes in buckets.items():
            rows_per_block = max(1, MAX_WORK_CELLS // width)
            for start in range(0, len(indexes), rows_per_block):
                rows = np.array(indexes[start:start + rows_per_block], dtype=np.intp)
                amounts = np.zeros((len(rows), width), dtype=np.float64)
                periods = np.zeros_like(amounts)
                for row, index in enumerate(rows):
                    bond = bonds[index]
                    count = len(bond.amounts)
                    amounts[row, :count] = bond.amounts
                    periods[row, :count] = bond.periods
                for array in (rows, amounts, periods):
                    array.setflags(write=False)
                blocks.append(_Block(rows, amounts, periods))

        frequencies = np.array([bond.frequency for bond in bonds], dtype=np.float64)
        accrued = np.array([bond.accrued_interest for bond in bonds], dtype=np.float64)
        frequencies.setflags(write=False)
        accrued.setflags(write=False)
        return cls(bonds, tuple(blocks), frequencies, accrued)

    def price(self, annual_yields: Sequence[Decimal]) -> BatchPrices:
        if len(annual_yields) != len(self._bonds):
            raise InputError("provide one annual yield per prepared bond")
        rates = np.empty(len(annual_yields), dtype=np.float64)
        for index, (annual_yield, bond) in enumerate(zip(annual_yields, self._bonds)):
            if (not isinstance(annual_yield, Decimal) or not annual_yield.is_finite()
                    or annual_yield <= -bond.frequency):
                raise InputError(f"{bond.bond_id}: yield must be a finite Decimal above {-bond.frequency}")
            rates[index] = float(annual_yield)
        if not np.isfinite(rates).all():
            raise BatchRangeError("an annual yield exceeds float64 range")

        periodic = rates / self._frequencies
        ordinary = periodic > -0.875
        log_base = np.empty_like(periodic)
        np.log1p(periodic, out=log_base, where=ordinary)
        for index in np.flatnonzero(~ordinary):
            # Retain the exact distance to -frequency before converting to float64.
            with calculation():
                base = float(_discount_base(annual_yields[index], self._bonds[index].frequency))
            if base <= 0.0:
                raise BatchRangeError(f"{self._bonds[index].bond_id}: discount base underflows float64")
            log_base[index] = np.log(base)

        dirty = np.empty_like(log_base)
        with np.errstate(over="ignore", under="ignore", invalid="ignore"):
            for block in self._blocks:
                values = np.multiply(-log_base[block.indexes, None], block.periods)
                if values.max() > _SAFE_DISCOUNT_EXPONENT or values.min() < -_SAFE_DISCOUNT_EXPONENT:
                    # Only real cash flows can have nonzero periods. Incorporate
                    # the amount before exponentiation for extreme discounts.
                    extreme = np.abs(values) > _SAFE_DISCOUNT_EXPONENT
                    values[extreme] += np.log(block.amounts[extreme])
                    np.exp(values, out=values)
                    np.multiply(values, block.amounts, out=values, where=~extreme)
                else:
                    np.exp(values, out=values)
                    np.multiply(values, block.amounts, out=values)
                dirty[block.indexes] = values.sum(axis=1)

        invalid = ~np.isfinite(dirty) | (dirty < np.finfo(np.float64).tiny)
        if invalid.any():
            bond_id = self._bonds[int(np.argmax(invalid))].bond_id
            raise BatchRangeError(f"{bond_id}: discounting exceeds the supported float64 range")
        return BatchPrices(dirty, dirty - self._accrued, self._accrued.copy())
