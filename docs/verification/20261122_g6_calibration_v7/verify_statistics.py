"""Recompute the declared planning sensitivities from their mathematical inputs."""
import json
import math
from pathlib import Path

from scipy.stats import beta,chi2

HERE=Path(__file__).resolve().parent
saved=json.loads((HERE/'calibration-rationale.json').read_text())
for row in saved['design_grid']:
    n=row['units']
    df=n-1
    for alpha,field in ((.05,'marginal_95_sd_upper_multiplier'),
                        (.05/4,'four_comparison_simultaneous_95_sd_upper_multiplier')):
        scale=math.sqrt(df/chi2.ppf(alpha,df))
        assert math.isclose(scale,row[field],rel_tol=1e-13)
first=next(row['units'] for row in saved['design_grid'] if row['marginal_95_sd_upper_multiplier']<=2)
assert first==saved['independent_units']==7
alpha=.05/16
u0=float(beta.ppf(1-alpha,1,256))
assert math.isclose((1-u0)**256,alpha,rel_tol=1e-12)
threshold=next(k for k in range(1,257) if u0-float(beta.ppf(alpha,k,257-k))<0)
declared=saved['zero_safety_margin_assessment']
assert math.isclose(u0,declared['zero_discordance_upper_n256'],rel_tol=1e-13)
assert threshold==declared['minimum_control_only_events_with_zero_full_only_for_upper_below_zero']
assert u0>0
print(json.dumps(dict(status='PASS_RECOMPUTED_DESIGN',units=first,zero_discordance_upper=u0,
                      first_negative_paired_difference_threshold=threshold)))
