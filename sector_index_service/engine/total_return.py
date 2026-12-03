from .corporate_actions import action_factors
def constituent_return(previous_close,current_close,actions=(),*,total_return):
 if previous_close<=0 or current_close<=0: raise ValueError("prices must be positive")
 ratio,dividend=action_factors(actions)
 gross=current_close*ratio+(dividend*ratio if total_return else 0.0)
 result=gross/previous_close-1.0
 if result < -1: raise ValueError("return below -100%")
 return result
