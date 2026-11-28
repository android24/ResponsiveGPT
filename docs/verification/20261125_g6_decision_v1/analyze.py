"""Read sealed development data; recompute decisions without new model calls."""
from collections import Counter,defaultdict
from contextlib import closing
import hashlib,json,math,sqlite3,statistics,sys
from pathlib import Path
from scipy.stats import beta,binom,chi2,t

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path.insert(0,str(ROOT/'src'))
from responsivegpt.application.g6_cloud_contract import source_hashes

ARMS=('fixed_profile','full_history_direct','transparent_update','respond_pattern_plus_transparent')
PARAMS=('following_margin_s','comfort_jerk_mps3','progress_speed_mps')
ARCHIVES={
 'v7':('20261122_g6_cloud_live_v7','d8c8e1eacfaf86a0b7bfe75abfa21b057af24620fe7c66ca3866b810170e4698'),
 'v8':('20261123_g6_cloud_live_v8','2d8bb90ae9c1f5e879803d5c1e98e19145ec27d7e1fad2d7c077f6db263baa3a'),
 'v9':('20261123_g6_cloud_live_v9','94f01b2ed35b7e14c4c995c24ee7c84b01a95a3361b097e37a7b279a10d177cb'),
 'v10':('20261123_g6_cloud_live_v10','d417b5ba2eac00c13fc1d304b09b0555fbf1c898f3950d5a07f1e655966da7a2'),
 'v11':('20261124_g6_cloud_live_v11','66ea6c1700add4f19267903101d5c65544f04d08895b24a44a31ff10fc1ff5b3')}

def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(name,obj):(HERE/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
def ref(p):return dict(path=str(p.relative_to(ROOT)),sha256=sha(p))
def close(a,b):assert math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-11),(a,b)

manifests={};batches={};verified=[]
for version,(folder,digest) in ARCHIVES.items():
    root=ROOT/'docs/verification'/folder
    assert sha(root/'manifest.json')==digest,(version,'manifest changed')
    manifest=read(root/'manifest.json')
    for name,want in manifest['files'].items():assert sha(root/name)==want,(version,name)
    manifests[version]=manifest
    batches[version]={r['slot_id']:r for r in read(root/'raw/batch-status.json')['runs']}
    verified.append(dict(version=version,manifest=ref(root/'manifest.json'),members=len(manifest['files'])))

latest=ROOT/'docs/verification'/ARCHIVES['v11'][0]
cohort=read(latest/'cumulative-content-review.json')
oldvar=read(latest/'variance-review.json')
latestplan=read(latest/'raw/development-plan.json')
assert source_hashes()==latestplan['source_sha256']
assert len(cohort['records'])==35 and cohort['statuses']=={'COMPLETED':22,'FAILED':10,'INTERRUPTED_OR_LAUNCH_FAILED':3}
units=defaultdict(dict);outcomes=[];failures=[];window_losses=[]
diagnostics=[];feedback_counts=defaultdict(Counter)
for record in cohort['records']:
    unit,arm=record['unit_id'],record['arm'];units[unit][arm]=record
    version=record['source_batch'];archive=ROOT/'docs/verification'/ARCHIVES[version][0]
    sid=record['slot_id'];root=archive/'raw/runs'/sid
    parent=batches[version][sid]
    assert parent['status']==record['batch_status']
    frozen=record.get('trajectory',{}).get('frozen',record.get('declared_missing_frozen',{}))
    observed=record['batch_status']=='COMPLETED' and frozen.get('status')=='observed'
    components=None
    if observed:
        components={p:statistics.mean(w['raw_behavior']['losses'][p] for w in frozen['windows']) for p in PARAMS}
        close(statistics.mean(components.values()),frozen['value'])
        for w in frozen['windows']:
            close(statistics.mean(w['raw_behavior']['losses'].values()),w['value'])
            window_losses.append(dict(unit_id=unit,arm=arm,window_s=w['window_s'],losses=w['raw_behavior']['losses']))
    capsule=root/'freeze-capsule.json'
    profile=read(capsule)['state'] if capsule.exists() else None
    counts=Counter()
    dbpath=root/'preferences.sqlite'
    if dbpath.exists():
        wal=dbpath.with_name(dbpath.name+'-wal')
        if wal.exists() and wal.stat().st_size:
            dbpath=archive/'replayed-sqlite'/dbpath.relative_to(archive/'raw')
            assert dbpath.is_file(),'Captured WAL needs previously sealed replay'
        with closing(sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            for status,reason,n in db.execute('SELECT status,reason,count(*) FROM feedback GROUP BY status,reason'):
                counts[status+':'+reason]+=n
        feedback_counts[arm].update(counts)
    item=dict(unit_id=unit,arm=arm,slot_id=sid,batch_status=record['batch_status'],source_batch=version,
        frames=record.get('trajectory',{}).get('frames',0),observed=observed,
        frozen_loss=frozen.get('value') if observed else None,loss_interval=frozen.get('identification_interval'),
        components=components,freeze_profile=profile,feedback_status_counts=dict(counts),raw_run=str(root.relative_to(ROOT)))
    outcomes.append(item)
    if record['batch_status']!='COMPLETED':
        details=[d for r in record.get('requests',{}).get('unresolved',[]) for d in r.get('details',[])]
        errors=[d.get('error_class') for d in details]
        http=[d.get('status_code') for d in details if d.get('status_code') is not None]
        trace=root/'g6-transport-errors.jsonl'
        classes=[c for line in trace.read_text().splitlines() for c in json.loads(line)['exception_classes']] if trace.exists() else []
        if 403 in http:category='provider_account_403'
        elif 'ConnectTimeout' in classes:category='connect_timeout'
        elif 'ReadTimeout' in classes:category='read_timeout'
        elif parent.get('failure_stage')=='verify_process_group_exit' or version=='v9':category='process_group_supervision'
        elif version in ('v7','v8') and record['batch_status']=='INTERRUPTED_OR_LAUNCH_FAILED':category='host_power_or_suspend'
        else:category='unclassified'
        failures.append(dict(unit_id=unit,arm=arm,slot_id=sid,status=record['batch_status'],category=category,
            frames=item['frames'],error_classes=errors,transport_chain=classes,http_statuses=http,
            parent_failure_stage=parent.get('failure_stage'),parent_reason=parent.get('reason'),source_batch=version))
assert len(units)==7 and all(len(r)==5 for r in units.values())
assert len(window_losses)==44 and not any(x['category']=='unclassified' for x in failures)
bykey={(r['unit_id'],r['arm']):r for r in outcomes}
comparisons={};precision={};safety={}
alpha=.05/8;internal_alpha=alpha/2;delta=.035;halfwidth=delta/2

def minimum_n(sd):
    if sd==0:return 2
    low,high=2,2
    while t.ppf(1-alpha,high-1)*sd/math.sqrt(high)>halfwidth:high*=2
    while low<high:
        mid=(low+high)//2
        if t.ppf(1-alpha,mid-1)*sd/math.sqrt(mid)<=halfwidth:high=mid
        else:low=mid+1
    return low

def upper(k,n,a):return 1. if k==n else float(beta.ppf(1-a,k+1,n-k))
def lower(k,n,a):return 0. if k==0 else float(beta.ppf(a,k,n-k+1))

def safety_event(r):
    trajectory=r.get('trajectory',{})
    counts=trajectory.get('counts',{})
    if counts.get('collision_frames',0)>0 or counts.get('hard_violation_frames',0)>0:return [1,1]
    if r['batch_status']=='COMPLETED' and trajectory.get('frames')==900:
        # Every completed trajectory was substantively checked in its sealed live review.
        return [0,0]
    return [0,1]

for arm in ARMS:
    pairs=[];bounds=[];diff_parts=defaultdict(list);risk_bounds=[];possible10=certain01=0
    for unit,records in sorted(units.items()):
        full,control=bykey[unit,'full'],bykey[unit,arm]
        a,b=full['loss_interval'],control['loss_interval'];assert a is not None and b is not None
        bounds.append([a[0]-b[1],a[1]-b[0]])
        if full['observed'] and control['observed']:
            difference=full['frozen_loss']-control['frozen_loss']
            pairs.append(dict(unit_id=unit,difference=difference))
            for p in PARAMS:diff_parts[p].append(full['components'][p]-control['components'][p])
        f,c=safety_event(records['full']),safety_event(records[arm])
        risk_bounds.append([f[0]-c[1],f[1]-c[0]])
        possible10+=int(f[1]==1 and c[0]==0)
        certain01+=int(f[1]==0 and c[0]==1)
    values=[p['difference'] for p in pairs];n=len(values);mean=statistics.mean(values);sd=statistics.stdev(values)
    sdu=math.sqrt((n-1)*sd**2/chi2.ppf(.05/4,n-1))
    interval=[sum(x[i] for x in bounds)/7 for i in (0,1)]
    close(mean,oldvar['comparisons'][arm]['reference_mean']);close(sd,oldvar['comparisons'][arm]['reference_sample_sd'])
    assert n==oldvar['comparisons'][arm]['observed_complete_pairs']
    for i in (0,1):close(interval[i],oldvar['comparisons'][arm]['full_cohort_identification_interval'][i])
    component_delta={p:statistics.mean(v) for p,v in diff_parts.items()}
    close(statistics.mean(component_delta.values()),mean)
    comparisons[arm]=dict(observed_pairs=n,declared_units=7,mean=mean,sd=sd,
        conditional_normal_theory_one_sided_upper=mean+t.ppf(1-alpha,n-1)*sd/math.sqrt(n),
        full_cohort_identification_interval=interval,component_loss_differences=component_delta,pairs=pairs,
        formal_inference=False,development_verdict='INCONCLUSIVE',hypothesis='Full minus control population mean < -0.035')
    precision[arm]=dict(observed_pairs=n,plugin_n=minimum_n(sd),conditional_joint_sd_upper=sdu,
        conditional_sd_upper_precision_n=minimum_n(sdu),halfwidth_at_256_using_sd_upper=float(t.ppf(1-alpha,255)*sdu/16),
        fits_256_pool_conditionally=minimum_n(sdu)<=256,not_a_formal_n_or_call_authorization=True)
    assert minimum_n(sdu)==oldvar['comparisons'][arm]['complete_pair_conditional_precision_n']
    u10=upper(possible10,7,internal_alpha);l01=lower(certain01,7,internal_alpha)
    close(binom.cdf(possible10,7,u10),internal_alpha)
    safety[arm]=dict(declared_units=7,possible_full_only=possible10,certain_control_only=certain01,
        finite_cohort_identification_interval=[sum(x[i] for x in risk_bounds)/7 for i in (0,1)],
        conditional_iid_paired_risk_difference_upper=u10-l01,upper_p10=u10,lower_p01=l01,
        internal_tail_alpha=internal_alpha,zero_margin_certified=False,
        iid_assumption_not_established_by_seven_deterministic_sim_units=True)

zero_256=upper(0,256,internal_alpha)
close(zero_256,1-internal_alpha**(1/256))
minimum_safety={}
for margin in (.01,.02,.03,.05):
    n=math.floor(math.log(internal_alpha)/math.log(1-margin))+1
    assert upper(0,n,internal_alpha)<margin and (n==1 or upper(0,n-1,internal_alpha)>=margin)
    minimum_safety[str(margin)]=dict(n=n,within_256=n<=256,n_is_sensitivity_only=True)
comfortable=sum(w['losses']['comfort_jerk_mps3']==0 for w in window_losses)
analysis=dict(status='RECOMPUTED_SEALED_G6_DEVELOPMENT_ANALYSIS',scientific_scope='G6 development only; not G7/G8 acceptance',
    source_archives=verified,source_identity_unchanged=True,source_files=len(latestplan['source_sha256']),
    cohort_statuses=cohort['statuses'],by_arm_statuses={a:dict(Counter(r['batch_status'] for r in outcomes if r['arm']==a)) for a in (*ARMS,'full')},
    independent_declared_units=7,complete_five_arm_units=cohort['method_equivalent_five_arm_units'],
    outcomes=outcomes,failures=failures,failure_taxonomy=dict(Counter(r['category'] for r in failures)),
    frozen_component_diagnostics=dict(observed_completed_windows=len(window_losses),zero_comfort_loss_windows=comfortable,
        loss_formula='equal mean across three components and two frozen windows',feedback_statuses={a:dict(c) for a,c in feedback_counts.items()},
        limitation='Low or zero comfort penalty does not establish recovery of the hidden jerk preference; update counts and paired component differences are descriptive, not isolated causal ablations.'),
    comparisons=comparisons,precision=precision,
    safety=dict(paired_bound_method='U_CP(p10_possible;alpha/16)-L_CP(p01_certain;alpha/16)',
        estimand='Full minus control probability of any collision/hard violation over each complete 900-frame unit',
        comparisons=safety,positive_margin_justified=False,conservative_zero_margin_candidate_only=True,
        zero_discordance_upper_at_256=zero_256,zero_margin_zero_discordance_finite_n=None,
        positive_margin_sensitivities=minimum_safety,comparison_to_manual_driving_not_measured=True),
    decision=dict(status='NO_GO_FORMAL_CURRENT_EVIDENCE',formal_N=None,formal_protocol_frozen=False,
        paid_calls_authorized=False,no_additional_model_calls=0,no_failed_or_unknown_retries=True,
        reasons=['Current seven-unit missingness leaves every full-cohort preference interval crossing zero.',
                 'No comparison clears the candidate substantive upper-bound rule even under the complete-pair normal-theory sensitivity calculation.',
                 'Positive simulator risk margin has no transferable numerical justification; zero-margin certification is not provided by zero-event data.',
                 'Conditional precision calculations for three comparisons exceed the existing 256-candidate pool and are not justified unconditional N estimates.']))
assert all(r['conditional_normal_theory_one_sided_upper']>=-delta for r in comparisons.values())
assert all(r['full_cohort_identification_interval'][0]<0<r['full_cohort_identification_interval'][1] for r in comparisons.values())
assert sum(analysis['failure_taxonomy'].values())==13
write('analysis.json',analysis)
write('input-integrity.json',dict(status='PASS',archives=verified,current_source_sha256=latestplan['source_sha256'],
    checked_inputs=[ref(latest/n) for n in ('cumulative-content-review.json','variance-review.json','raw/development-plan.json')],real_model_calls=0))
print(json.dumps(dict(decision=analysis['decision']['status'],statuses=analysis['cohort_statuses'],taxonomy=analysis['failure_taxonomy'],
    zero_comfort_windows=comfortable,observed_windows=len(window_losses),precision=precision,safety_zero_256=zero_256,safety_n_sensitivity=minimum_safety),ensure_ascii=False))
