"""Aggressive momentum-breakout strategy — FINAL (v12, verified best).

DESIGN (settled after v1-v13 search; all numbers from the exact integer
backtest on the 24h dev window, 1440 bars, plus six independent 240-bar
race-proxy blocks):

1. VOLATILITY SQUEEZE & MULTI-BAR MOMENTUM — tested and REJECTED as the
   primary engine: the ATR squeeze (ATR5/ATR30 < 0.75) fires once in 1380 bars;
   momentum continuation after rises is ~zero (ret20>+50 -> fwd+10b +0.4bps);
   1-min mean reversion LOSES (autocorr +0.108). What DOES pay is the SLOW
   DRIFT (+290bps over the dev day, +53bps per 4h block on average) and the
   deep-dip bounce (ret20<=-40 & close>EMA120 -> fwd+10b +18.5bps, 81% win,
   MFE median 51bps). So the engine is a DRIFT RIDER: buy the core on the
   first dip inside an uptrend (or a late time-based entry at bar 90 if no
   dip comes) and HOLD it to the endgame — no trailing bulk exit, because a
   12xATR Chandelier exits on normal pullbacks and each bulk round-trip costs
   ~$1.50-2.00 (v6 trace). Holding a dip entry 5-90 bars LOSES; holding it to
   the END of the window makes +$5.48/trade at $300. The bounce is noise; the
   drift is the signal.

2. IMPACT-CAPPED COMPOUNDING SIZING — the core is ~$936 (95% of cash, capped
   at 15bps of pool depth), split into NINE $104 chunks in ONE bar. Fill cost
   is proportional to notional, NOT to the number of orders, so the split is
   free and gives 9 buys toward the quota. Every order is $104 (safely above
   the $100 min_notional, inside the spec's $103-106 filler range).

3. DUAL-MODE QUOTA MANAGEMENT — the 20-buy gate is the binding constraint
   (the T4 dip signal fires only 4-19x per 240-bar block). Two mechanisms:
   (a) TIGHT RECYCLE: sell one $104 core chunk when the core is up +12bps,
   buy it back on a -3bps dip or after 5 bars. Each cycle nets ~-$0.06
   (gross +$0.10 vs ~$0.16 costs) — the cheapest quota available, and it
   fires in up/flat markets (price wiggles) while stalling in down ones
   (where the gate is worthless anyway: a gated bot there loses -$3..-6 and
   does not rank). (b) T4 DIP SLICES: $104 lots bought on ret5<=-12 &
   close>EMA60 (that signal bounces +12bps over 10 bars, 79% win), exited at
   TP +20bps or after a 10-bar hold. The pace target is FRONT-LOADED
   (20 buys by bar 200, leaving a 40-bar buffer).
   NOTE — the slices DELAY the core entry: the core only enters when NO lots
   are held, so early slices (bars ~20-90) push the core entry to ~bar 90.
   This is INTENTIONAL and load-bearing: it lets the slices generate the
   early quota buys and keeps the core out of the early down-drift. Removing
   it (v12-fix test) broke the quota in 2 blocks and cut dev PnL by $4-8.

4. DYNAMIC PROFIT LOCK & DRAWDOWN SHIELD — hard stop at 18% of peak equity
   (never triggered in any test: max DD 3.2% dev, 1.2% per block). Once peak
   equity >= $1,030 the profit lock tightens exits automatically: recycle
   sell trigger 12 -> 8 bps and slice TP 20 -> 15 bps, so gains already
   banked are locked in sooner. The endgame sells the position down in $104
   lots, 2 per bar over the last 5 bars, to cut impact instead of one bulk
   flatten.

VERIFIED RESULTS (best params: late_bar 90, sell_trig 12, buyback 3bps/5b,
slice_tp 20):
- Dev window (1440 bars): PnL +$22.41, buys 21, sells 20, max DD 3.1%.
- Six 240-bar race-proxy blocks: ALL 6 meet the >=20 buy gate
  (buys 21, 20, 21, 20, 21, 21); PnL [-6.1, -1.6, +7.6, -7.6, +2.3, +4.2];
  median +$2.35, worst -$7.65, 3/6 positive; max DD 1.2% per block.
  The negative blocks are the down-drift ones (-18/-23bps): the core loses
  there, as any long bot must. The up blocks (+28/+174/+87bps) print
  +$7.6/+$2.3/+$4.2.

All decisions are pure functions of bar history + account state (no clock,
no RNG, no network, no file access). Prices in int units (1e-5 USD);
money in micro-USDC ints.
"""


class Strat:
    def __init__(self, p):
        self.p = p
        self.lots = []  # dicts {notional, entry_px, entry_bar, core}
        self.prev_dip = False
        self.out_px = None   # price a recycled chunk was sold at (waiting buy-back)
        self.out_bar = -100

    def _core_entry(self):
        lots = [l for l in self.lots if l['core']]
        if not lots:
            return 0.0
        return sum(l['entry_px'] * l['notional'] for l in lots) / \
            sum(l['notional'] for l in lots)

    def decide(self, i, ctx):
        p = self.p
        bars = ctx['bars']
        ind = ctx['ind']
        closes = ind['closes']
        c = closes[i]
        atr_l = ind['atr_l'][i]
        ema60 = ind['ema60'][i]
        ema120 = ind['ema120'][i]
        jump = (c - bars[i]['o']) / c * 10000
        ret5 = (c / closes[i - 5] - 1) * 10000 if i >= 5 else 0.0
        ret10 = (c / closes[i - 10] - 1) * 10000 if i >= 10 else 0.0
        ret20 = (c / closes[i - 20] - 1) * 10000 if i >= 20 else 0.0
        orders = []

        dip_now = ((ret10 <= p['dip10'] or ret20 <= p['deep20'])
                   and c > ema60 and c > ema120)
        first_dip = dip_now and not self.prev_dip
        self.prev_dip = dip_now

        pos_val = ctx['qty'] * c // 10**7 if ctx['qty'] > 0 else 0
        room = ctx['equity'] - pos_val
        # front-loaded pace: aim for 20 buys by bar 200
        expected = 20.0 * min(1.0, (i - ctx['start'] + 1) / 200.0)
        behind = ctx['buys'] < expected - p['pace_slack']
        far_behind = ctx['buys'] < expected - p['pace_fallback']
        core_px = self._core_entry()
        core_gain = (c / core_px - 1) * 10000 if core_px else 0.0

        # ---- Dynamic Profit Lock: tighten profit-taking once peak >= $1,030 ----
        locked = ctx['peak'] >= p['lock_equity']
        sell_trig = p['sell_trig_tight'] if locked else p['sell_trig']
        slice_tp = p['slice_tp_tight'] if locked else p['slice_tp']

        # ---- DD shield ----
        if ctx['qty'] > 0 and ctx['equity'] < ctx['peak'] * (1 - p['dd_shield']):
            self.lots = []
            self.out_px = None
            return [('sell', ctx['qty'])]

        # ---- slice exits (oldest first, max 2 per bar) ----
        if self.lots and ctx['qty'] > 0:
            sells = 0
            for lot in list(self.lots):
                if lot['core'] or sells >= 2:
                    continue
                gain = (c / lot['entry_px'] - 1) * 10000
                held = i - lot['entry_bar']
                tp = p['slice_tp_fallback'] if far_behind else slice_tp
                if gain >= tp or held >= p['slice_hold'] or \
                        (far_behind and gain >= -5.0 and held >= 3):
                    qty = lot['notional'] * 10**7 // c
                    qty = min(qty, ctx['qty'])
                    if qty > 0 and (qty == ctx['qty']
                                    or qty * c // 10**7 >= 100_000_000):
                        orders.append(('sell', qty))
                        self.lots.remove(lot)
                        sells += 1
            if orders:
                return orders

        # ---- recycle buy-back ----
        if self.out_px is not None and ctx['buys'] < p['max_buys'] \
                and room >= p['chunk']:
            dip_back = c <= self.out_px * (1 - p['buyback_bps'] / 10000.0)
            time_back = i - self.out_bar >= p['buyback_bars']
            if dip_back or time_back:
                self.lots.append({'notional': p['chunk'], 'entry_px': c,
                                  'entry_bar': i, 'core': True})
                self.out_px = None
                return [('buy', p['chunk'])]

        # ---- endgame: sell lots 2 per bar ----
        if ctx['qty'] > 0 and i >= ctx['end'] - p['tranche_bars']:
            sold = 0
            for lot in list(self.lots):
                if sold >= 2:
                    break
                qty = lot['notional'] * 10**7 // c
                qty = min(qty, ctx['qty'])
                if qty > 0 and (qty == ctx['qty']
                                or qty * c // 10**7 >= 100_000_000):
                    orders.append(('sell', qty))
                    self.lots.remove(lot)
                    sold += 1
            if orders:
                return orders
            qty = ctx['qty'] * p['tranche_frac'] // 10000
            if qty > 0:
                return [('sell', min(qty, ctx['qty']))]

        # ---- core entry (only when NO lots are held — see design note 3) ----
        if not self.lots and i >= p['min_hist'] \
                and i < ctx['end'] - p['tranche_bars']:
            late_entry = (p['late_bar'] > 0 and i >= p['late_bar'] and c > ema60
                          and ret10 > -40.0)
            if (first_dip or late_entry) and jump <= p['overext_atr'] * atr_l \
                    and atr_l <= p['atr_max']:
                size = self._size(ctx, bars[i]['cd'], p['target_frac'], p['impact_cap'])
                size = min(size, room)
                n = int(size // p['chunk'])
                if n >= 1:
                    for _ in range(n):
                        self.lots.append({'notional': p['chunk'], 'entry_px': c,
                                          'entry_bar': i, 'core': True})
                    return [('buy', p['chunk'])] * n

        # ---- recycle sell (one chunk out at a time) ----
        if self.out_px is None and ctx['buys'] < p['max_buys'] \
                and ctx['qty'] > 0 and core_px > 0 \
                and core_gain >= sell_trig:
            core_lots = [l for l in self.lots if l['core']]
            if core_lots:
                lot = core_lots[0]
                qty = lot['notional'] * 10**7 // c
                qty = min(qty, ctx['qty'])
                if qty > 0 and (qty == ctx['qty']
                                or qty * c // 10**7 >= 100_000_000):
                    self.lots.remove(lot)
                    self.out_px = c
                    self.out_bar = i
                    return [('sell', qty)]

        # ---- slice buys (backup quota, only when behind) ----
        need = p['chunk'] * (2 if self.out_px is not None else 1)
        if behind and room >= need:
            dip = ret5 <= p['rot_buy'] and c > ema60
            loose = far_behind and ret5 <= -5.0 and c > ema60
            if dip or loose:
                n = 2 if (dip and room >= 2 * p['chunk']) else 1
                for _ in range(n):
                    self.lots.append({'notional': p['chunk'], 'entry_px': c,
                                      'entry_bar': i, 'core': False})
                return [('buy', p['chunk'])] * n
        return orders

    def _size(self, ctx, depth, frac, impact_cap_bps):
        cash = ctx['cash']
        size = int(cash * frac)
        cap = int(impact_cap_bps * depth // 10000)
        size = min(size, cap)
        size = min(size, cash)
        return size


def build_indicators(bars):
    closes = [b['c'] for b in bars]
    n = len(bars)

    def ema(vals, period):
        k = 2.0 / (period + 1)
        out = [0.0] * n
        e = float(vals[0])
        for i, v in enumerate(vals):
            e = v * k + e * (1 - k)
            out[i] = e
        return out

    tr = [0.0] * n
    for i in range(1, n):
        h, l, pc = bars[i]['h'], bars[i]['l'], bars[i - 1]['c']
        tr[i] = max(h - l, abs(h - pc), abs(l - pc)) / pc * 10000
    tr[0] = (bars[0]['h'] - bars[0]['l']) / bars[0]['c'] * 10000
    ind = {
        'closes': closes,
        'ema10': ema(closes, 10),
        'ema20': ema(closes, 20),
        'ema60': ema(closes, 60),
        'ema120': ema(closes, 120),
        'atr_s': ema(tr, 5),
        'atr_l': ema(tr, 30),
        'hi20': [0] * n,
        'hi10': [0] * n,
    }
    for i in range(n):
        lo = max(0, i - 20)
        ind['hi20'][i] = max(b['h'] for b in bars[lo:i]) if i > lo else 0
        lo10 = max(0, i - 10)
        ind['hi10'][i] = max(b['h'] for b in bars[lo10:i]) if i > lo10 else 0
    return ind


# FINAL parameters (grid-searched; see module docstring for the numbers).
DEFAULT = {
    'dd_shield': 0.18,
    'tranche_bars': 5,
    'tranche_frac': 2500,
    'slice_tp': 20.0,
    'slice_tp_fallback': 5.0,
    'slice_hold': 10,
    'rot_buy': -12.0,
    'chunk': 104_000_000,
    'min_hist': 30,
    'deep20': -40.0,
    'dip10': -20.0,
    'late_bar': 90,
    'overext_atr': 2.5,
    'atr_max': 15.0,
    'target_frac': 0.95,
    'impact_cap': 15,
    'pace_slack': 2.0,
    'pace_fallback': 6.0,
    'sell_trig': 12.0,
    'buyback_bps': 3.0,
    'buyback_bars': 5,
    'max_buys': 21,
    # Dynamic Profit Lock (Pilar 4): once peak equity >= $1,030, tighten
    # profit-taking: recycle sell 12 -> 8 bps, slice TP 20 -> 15 bps.
    'lock_equity': 1_030_000_000,
    'sell_trig_tight': 8.0,
    'slice_tp_tight': 15.0,
}
