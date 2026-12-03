def instrument_market_cap(observation):
 if observation.close<=0 or observation.shares_outstanding<=0: raise ValueError("price and shares must be positive")
 return float(observation.close)*float(observation.shares_outstanding)
def aggregate_market_cap(observations):
 rows=list(observations)
 if not rows: raise ValueError("empty market-cap basket")
 return sum(instrument_market_cap(row) for row in rows)
