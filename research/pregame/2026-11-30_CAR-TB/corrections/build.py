from pm2 import *
import time; t=time.time()
st=load(range(2018,2027)); P=build_pool(st); P.to_parquet('pool2.parquet'); print("pool rows",len(P),P.groupby('role').size().to_dict(),round(time.time()-t),"s")
# compare with original full-season role assignment: share of rows whose player differs
