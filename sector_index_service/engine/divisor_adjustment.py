def adjust_divisor(previous_divisor,pre_event_market_value,post_event_market_value):
 if min(previous_divisor,pre_event_market_value,post_event_market_value)<=0: raise ValueError("divisor and pre/post market values must be positive")
 return previous_divisor*post_event_market_value/pre_event_market_value
