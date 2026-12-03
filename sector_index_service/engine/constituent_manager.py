def active_constituents(constituents,group_code,day):
 return tuple(sorted({c.ins_code for c in constituents if c.group_code==group_code and c.active_on(day)}))
def monthly_rebalance_due(previous_date,current_date):
 return previous_date is None or previous_date[:7]!=current_date[:7]
