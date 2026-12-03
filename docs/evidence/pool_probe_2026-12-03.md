# What moves a new subnet's pool on the official localnet (readiness B1, 3 Dec)

`tools/pool_probe.py` in the real-mode parity job (CI run 47221123279): it registers a
subnet, activates it, and reads every block the terms `run_coinbase.rs` writes. That run
came after several scenarios on the same chain, so the new subnet (netuid 8) shared the
emission with older subnets.

Raw output (first line: network-wide settings; then the new subnet and subnet 1 at the first
three and last two of 40 blocks):

```
{"netuid": 8, "globals": {"EmissionGateBar": {"bits": 41750700400122596}, "EmissionBarRank": 32, "EmissionBarQuantile": {"bits": 11252513884962826240}, "EmissionGateExponent": {"bits": 55340232221128654848}, "TaoWeight": 971718665099567868, "SubnetMovingAlpha": {"bits": 12885}, "TotalStake": 127611404047051, "BlockEmission": 1000000000}}
1384 new {'SubnetTAO': 63599142852116, 'SubnetAlphaIn': 49883102834044, 'SubnetMovingPrice': {'bits': 0}, 'SubnetTaoInEmission': 0, 'SubnetAlphaInEmission': 0, 'SubnetExcessTao': 0, 'SubnetProtocolAlpha': 0, 'MinerBurned': {'bits': 0}, 'FirstEmissionBlockNumber': 1382, 'SubnetEmissionEnabled': True}
     sn1 {'SubnetTAO': 10000000000, 'SubnetAlphaIn': 10000000000, 'SubnetMovingPrice': {'bits': 0}, 'SubnetTaoInEmission': 0, 'SubnetAlphaInEmission': 0, 'SubnetExcessTao': 0, 'SubnetProtocolAlpha': 0, 'MinerBurned': {'bits': 0}, 'FirstEmissionBlockNumber': None, 'SubnetEmissionEnabled': True}
1385 new {'SubnetTAO': 63599142852116, 'SubnetAlphaIn': 49883102834044, 'SubnetMovingPrice': {'bits': 0}, 'SubnetTaoInEmission': 0, 'SubnetAlphaInEmission': 0, 'SubnetExcessTao': 0, 'SubnetProtocolAlpha': 0, 'MinerBurned': {'bits': 0}, 'FirstEmissionBlockNumber': 1382, 'SubnetEmissionEnabled': True}
     sn1 {'SubnetTAO': 10000000000, 'SubnetAlphaIn': 10000000000, 'SubnetMovingPrice': {'bits': 0}, 'SubnetTaoInEmission': 0, 'SubnetAlphaInEmission': 0, 'SubnetExcessTao': 0, 'SubnetProtocolAlpha': 0, 'MinerBurned': {'bits': 0}, 'FirstEmissionBlockNumber': None, 'SubnetEmissionEnabled': True}
1386 new {'SubnetTAO': 63599142852116, 'SubnetAlphaIn': 49883102834044, 'SubnetMovingPrice': {'bits': 0}, 'SubnetTaoInEmission': 0, 'SubnetAlphaInEmission': 0, 'SubnetExcessTao': 0, 'SubnetProtocolAlpha': 0, 'MinerBurned': {'bits': 0}, 'FirstEmissionBlockNumber': 1382, 'SubnetEmissionEnabled': True}
     sn1 {'SubnetTAO': 10000000000, 'SubnetAlphaIn': 10000000000, 'SubnetMovingPrice': {'bits': 0}, 'SubnetTaoInEmission': 0, 'SubnetAlphaInEmission': 0, 'SubnetExcessTao': 0, 'SubnetProtocolAlpha': 0, 'MinerBurned': {'bits': 0}, 'FirstEmissionBlockNumber': None, 'SubnetEmissionEnabled': True}
1422 new {'SubnetTAO': 63599142853571, 'SubnetAlphaIn': 49883102832912, 'SubnetMovingPrice': {'bits': 36}, 'SubnetTaoInEmission': 0, 'SubnetAlphaInEmission': 0, 'SubnetExcessTao': 357, 'SubnetProtocolAlpha': 1132, 'MinerBurned': {'bits': 0}, 'FirstEmissionBlockNumber': 1382, 'SubnetEmissionEnabled': True}
     sn1 {'SubnetTAO': 10000000000, 'SubnetAlphaIn': 10000000000, 'SubnetMovingPrice': {'bits': 0}, 'SubnetTaoInEmission': 0, 'SubnetAlphaInEmission': 0, 'SubnetExcessTao': 0, 'SubnetProtocolAlpha': 0, 'MinerBurned': {'bits': 0}, 'FirstEmissionBlockNumber': None, 'SubnetEmissionEnabled': True}
1423 new {'SubnetTAO': 63599142854016, 'SubnetAlphaIn': 49883102832563, 'SubnetMovingPrice': {'bits': 38}, 'SubnetTaoInEmission': 0, 'SubnetAlphaInEmission': 0, 'SubnetExcessTao': 445, 'SubnetProtocolAlpha': 1481, 'MinerBurned': {'bits': 0}, 'FirstEmissionBlockNumber': 1382, 'SubnetEmissionEnabled': True}
     sn1 {'SubnetTAO': 10000000000, 'SubnetAlphaIn': 10000000000, 'SubnetMovingPrice': {'bits': 0}, 'SubnetTaoInEmission': 0, 'SubnetAlphaInEmission': 0, 'SubnetExcessTao': 0, 'SubnetProtocolAlpha': 0, 'MinerBurned': {'bits': 0}, 'FirstEmissionBlockNumber': None, 'SubnetEmissionEnabled': True}
```

What it shows:

- **How the pool starts** (now ported, D20): the pool held 63,599 TAO and 49,883 alpha. The
  TAO is the lock paid, which had doubled with each earlier registration. The alpha is
  lock / the median alpha price of the existing subnets. Lite had used 1,000 TAO at price 1.
- **What happens each block on a busy chain:** TAO-in and alpha-in emission are 0, and a
  few hundred rao of excess TAO buy alpha (`SubnetExcessTao`, `SubnetProtocolAlpha`).
  The new subnet's moving-average price is still near 0, so its share of the 1 TAO a block
  is tiny.
- **The emission gate is active** (`EmissionGateBar` above 0, rank 32, exponent 3), and so
  is the TAO weight.

On a **fresh** chain the same scenario's subnet is the only one emitting, so it gets the
whole 1 TAO a block, mostly as excess TAO buying alpha. That is the remaining staking
difference (LIMITATIONS B12): the staking parity job, run first on the fresh chain, still
shows owner dividends 0.840 on Lite against 0.861 on Real (real-mode run 47226556323).