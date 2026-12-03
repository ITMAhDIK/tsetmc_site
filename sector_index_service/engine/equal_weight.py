def weighted_return(returns,weights):
 if not returns or set(returns)!=set(weights): raise ValueError("returns and weights must have same non-empty keys")
 if any(w<0 for w in weights.values()) or sum(weights.values())<=0: raise ValueError("invalid weights")
 return sum(returns[k]*weights[k] for k in returns)/sum(weights.values())
def equal_weight_return(returns):
 if not returns: raise ValueError("empty return basket")
 return sum(returns.values())/len(returns)
