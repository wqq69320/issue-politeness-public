"""Probability-weighted linear associations within projects of the window sample.

Use --help for input paths. Only frozen, local data are read. The design
directory is also available as prob/ inside the probability cohort release.
"""
import argparse
import gzip
import hashlib
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sources import PROBABILITY, PROBABILITY_ISSUES
from scipy import linalg, stats


HERE = Path(__file__).resolve().parent
KEY = ['repo_id', 'number']
B2 = 'strat_tfidf_mean'
RIDGE = 'tfidf_reg_mean'
CONTROL = ['uses_template', 'kind', 'log_words', 'has_code', 'has_log', 'env_filled',
           'n_images', 'n_links', 'self_structured', 'is_contributor', 'weekend', 'month']
FACTORS = {'kind', 'opening_kind', 'month'}
TEXT_CONTROLS = set(CONTROL) - {'month','weekend','is_contributor'}


@dataclass
class Design:
    ids: list
    names: list
    population: np.ndarray
    size: np.ndarray
    pi: np.ndarray
    variance_kernel: np.ndarray
    joint: np.ndarray


def from_probabilities(ids, names, populations, sizes, ps, joint):
    ps = np.asarray(ps,dtype=float)
    joint = np.asarray(joint,dtype=float)
    product = ps[:,None] * ps[None,:]
    if joint.shape != product.shape or not np.allclose(joint, joint.T) or not np.allclose(np.diag(joint), ps):
        raise ValueError('Malformed project inclusion matrix.')
    if not (np.all(joint>0) and np.all(joint<=np.minimum.outer(ps,ps)+1e-12) and np.all(ps<=1)):
        raise ValueError('Impossible joint or marginal project inclusion probability.')
    kernel = (1-product/joint)/product
    return Design(ids, names, np.array(populations), np.array(sizes), ps, kernel, joint)


def write_portable(design, sample, dest):
    ids = design.ids
    by_repo = sample.groupby('repo_id').number.apply(lambda x: sorted(map(int,x)))
    bundle = dict(version=1,design='certified_census_srs_issues',ids=ids,names=design.names,
        population=design.population.tolist(),selected_numbers=[by_repo[rid] for rid in ids],
        project_marginals=design.pi.tolist(),joint_lower_triangle=design.joint[np.tril_indices(len(ids))].tolist())
    with gzip.open(dest,'wt',encoding='utf-8') as file:
        json.dump(bundle,file,separators=(',',':'))


def load_portable(path, sample):
    with gzip.open(path,'rt') as file:
        b = json.load(file)
    if b['version']!=1 or b['design']!='certified_census_srs_issues':
        raise ValueError('Incompatible frozen probability file')
    ids, pi = b['ids'], b['project_marginals']
    if len(ids)!=len(set(ids)) or set(ids)!=set(sample.repo_id):
        raise ValueError('Frozen project IDs differ from the supplied issues')
    groups = sample.groupby('repo_id')
    sizes = []
    for i,rid in enumerate(ids):
        d = groups.get_group(rid)
        N = b['population'][i]
        sizes.append(len(d))
        if (set(d.number)!=set(b['selected_numbers'][i]) or len(d)!=min(100,N)
                or not d.repo.eq(b['names'][i]).all() or not np.allclose(d.repo_weight,1/pi[i])
                or not np.allclose(d.issue_weight,N/(len(d)*pi[i]))):
            raise ValueError(f'Frozen design differs from the supplied issue draw for {rid}')
    joint = np.zeros((len(ids),len(ids)))
    a,bidx = np.tril_indices(len(ids))
    joint[a,bidx] = joint[bidx,a] = b['joint_lower_triangle']
    return from_probabilities(ids,b['names'],b['population'],sizes,pi,joint)


def load_design(folder, sample):
    portable = folder / 'project_probabilities.json.gz'
    if not (folder/'selected_projects.json').is_file() and portable.is_file():
        return load_portable(portable,sample)
    sys.path.insert(0, str(folder.resolve()))
    import weights
    from estimates import project_design

    projects = json.loads((folder / 'selected_projects.json').read_text())
    q3, _, _, _ = project_design(projects)
    if not np.all(np.array(q3) == 1):
        raise ValueError('This analysis specifically requires the census of certified projects.')
    names = [p['repo'] for p in projects]
    ids = [int(p['repo_id']) for p in projects]
    if len(set(ids)) != len(ids) or set(sample.repo_id) != set(ids):
        raise ValueError('Frozen project and issue populations must agree.')
    by_repo = sample.groupby('repo_id').groups
    occ = []
    populations, sizes, ps, thinning = [], [], [], []
    for rid, p in zip(ids, projects):
        d = sample.loc[by_repo[rid]]
        N = int(p['N_eligible'])
        if set(d.number) != {int(row['number']) for row in p['selected']} or len(d) != min(100, N):
            raise ValueError(f'Incorrect issue draw for {rid}')
        if d.repo.nunique() != 1 or d.repo.iloc[0].casefold() != p['repo'].casefold():
            raise ValueError(f'Issue and project names differ for {rid}')
        frame = folder / 'screen-cache-v1' / str(rid) / 'inventory.json'
        rows, _ = weights.timestamps(p['repo'], frame)
        occupancy = weights.occupied_minutes(rows)
        pr = weights.inclusion(occupancy)
        q = float(p['q2'])
        if not (0 < q <= 1 and np.isclose(pr, p['pi_window'], rtol=1e-9, atol=1e-14)
                and np.allclose(d.repo_weight, 1 / (pr*q))
                and np.allclose(d.issue_weight, N / (len(d)*pr*q))):
            raise ValueError(f'Invalid or incompatible design probabilities for {rid}')
        occ.append(occupancy)
        populations.append(N)
        sizes.append(len(d))
        ps.append(pr*q)
        thinning.append(q)
    ps = np.asarray(ps)
    joint = np.diag(ps)
    for i in range(len(ps)):
        for j in range(i):
            both = weights.joint_inclusion(occ[i], occ[j]) * thinning[i] * thinning[j]
            if both <= 0:
                raise ValueError('Zero joint probability for a sampled pair of projects')
            joint[i,j] = joint[j,i] = both
    return from_probabilities(ids,names,populations,sizes,ps,joint)


def numeric(x):
    return pd.to_numeric(x.replace({'True':1, 'False':0}), errors='raise').astype(float)


def load(args):
    issue_cols = set(KEY + ['repo', 'pi_window', 'repo_weight', 'issue_weight', 'N_eligible',
                            'first_any_complete', 'first_maint_complete', 'first_any_hours', 'last_edited_at',
                            'resp_24h', 'resp_7d', 'resp_30d', 'maint_7d', 'opening_text_recovered'])
    issue = pd.read_csv(args.issues, usecols=lambda c: c in issue_cols)
    if issue.duplicated(KEY).any():
        raise ValueError('Repeated issue draw')
    for c in ['first_any_complete','first_maint_complete','resp_24h','resp_7d','resp_30d','maint_7d','opening_text_recovered']:
        issue[c] = numeric(issue[c])
    for c, known in [('resp_7d','first_any_complete'), ('resp_24h','first_any_complete'),
                     ('resp_30d','first_any_complete'), ('maint_7d','first_maint_complete')]:
        if not issue[c].dropna().isin([0,1]).all() or not issue[c].notna().equals(issue[known].eq(1)):
            raise ValueError(f'Inconsistent binary outcome or verification flag for {c}')
    short_hours = numeric(issue.first_any_hours).where(issue.resp_30d.eq(1))
    if not short_hours.notna().equals(issue.resp_30d.eq(1)) or not short_hours.dropna().between(0,720).all():
        raise ValueError('First-human times inconsistent with 30-day response.')
    issue['log_hours_30d'] = np.log10(short_hours+1/60)
    feature_cols = set(KEY + CONTROL + ['excluded','dup','n_sent', B2, RIDGE,
                                         'opening_'+B2, 'opening_n_sent','opening_excluded','opening_dup',
                         'opening_current_body_identical','opening_current_title_identical'] + ['opening_'+c for c in TEXT_CONTROLS])
    feat = pd.read_csv(args.features, usecols=lambda c: c in feature_cols, low_memory=False)
    if feat.duplicated(KEY).any():
        raise ValueError('Repeated feature keys')
    d = issue.merge(feat, on=KEY, how='left', validate='one_to_one', indicator=True)
    if not d._merge.eq('both').all():
        raise ValueError('Missing issue features')
    d = d.drop(columns='_merge')
    if args.ever is not None:
        ever = pd.read_csv(args.ever, usecols=KEY+['ever_complete','ever_responded','ever_first_any_hours'])
        d = d.merge(ever, on=KEY, how='left', validate='one_to_one')
        d['resp_ever'] = numeric(d.ever_responded).where(numeric(d.ever_complete).eq(1))
        ever_hours = numeric(d.ever_first_any_hours).where(d.resp_ever.eq(1))
        if not ever_hours.notna().equals(d.resp_ever.eq(1)) or (ever_hours.dropna()<0).any():
            raise ValueError('First-human times inconsistent with lifetime response.')
        d['log_hours_ever'] = np.log10(ever_hours+1/60)
        if not d.resp_ever.dropna().isin([0,1]).all():
            raise ValueError('Invalid lifetime response')
    for c in ['excluded','dup','n_sent',B2,RIDGE,'opening_'+B2] + [c for c in CONTROL if c not in FACTORS]:
        d[c] = numeric(d[c])
    return d


def matrix(d, score, controls):
    columns = [(d[score]/0.10).rename('score_per_tenth')]
    for c in controls:
        if c in FACTORS:
            levels = pd.get_dummies(d[c], prefix=c, drop_first=True, dtype=float)
            columns.append(levels)
        else:
            columns.append(d[c])
    return pd.concat(columns, axis=1)


def pair_variance(z, residual, n, N, scale):
    # 비복원 단순무작위 표집의 쌍평균 분산 (선형화 고정)
    # 분석 대상 밖 이슈가 포함된 쌍의 커널은 0
    if n == N or len(z) < 2:
        return 0.
    if n < 4:
        raise ValueError('Exact pair variance needs four drawn issues outside a census.')
    h = (z[:,None] - z) * (residual[:,None] - residual) / 2
    total = h.sum() / 2
    same = (h*h).sum() / 2
    touching = (h.sum(axis=1)**2).sum() - 2*same
    separate = total**2 - same - touching
    p2 = n*(n-1) / (N*(N-1))
    p3 = p2*(n-2) / (N-2)
    p4 = p3*(n-3) / (N-3)
    return (scale/math.comb(int(n),2))**2 * (
        (1-p2)*same + (1-p2*p2/p3)*touching + (1-p2*p2/p4)*separate)


def solve(gram, rhs):
    # 종속인 통제항만 제거하고 점수 계수 식별 여부 확인
    k = gram.shape[0]
    kept = [0]
    # 열 단위 차이가 랭크 판정에 미치는 영향 방지
    units = np.sqrt(np.maximum(np.diag(gram),0.))
    candidates = np.flatnonzero(units[1:] > 0) + 1
    if len(candidates):
        norm = gram[np.ix_(candidates,candidates)] / np.outer(units[candidates],units[candidates])
        _, R, piv = linalg.qr(norm, pivoting=True)
        rank = np.sum(np.abs(np.diag(R)) > 1e-10*abs(R[0,0]))
        kept.extend(sorted(candidates[piv[:rank]]))
    kept = np.array(kept)
    if units[0] == 0:
        return None
    norm = gram[np.ix_(kept,kept)] / np.outer(units[kept],units[kept])
    if np.linalg.eigvalsh(norm).min() < 1e-10:
        return None
    factor = linalg.cho_factor(norm, check_finite=True)
    beta = np.zeros(k)
    beta[kept] = linalg.cho_solve(factor, rhs[kept]/units[kept])/units[kept]
    axis = np.zeros(k)
    axis[0] = 1
    influence = np.zeros(k)
    influence[kept] = linalg.cho_solve(factor,axis[kept]/units[kept])/units[kept]
    return beta, influence, kept, float(np.linalg.cond(norm))


def fit(d, design, domain, score, outcome, controls, scenario, estimand, method):
    is_time = outcome.startswith('log_hours_')
    domain = domain & d[[score, outcome]+controls].notna().all(axis=1)
    all_x = matrix(d,score,controls)
    X, y = all_x.to_numpy(float), d[outcome].to_numpy(float)
    by_repo = d.groupby('repo_id').indices
    k = X.shape[1]
    frame_mass = design.population.astype(float) if estimand=='equal_issue' else np.ones(len(design.ids))
    pair_mass = frame_mass * (design.population-1)/design.population
    domain = domain.to_numpy(bool)
    gram = np.zeros((k,k))
    rhs = np.zeros(k)
    groups = []
    for i, rid in enumerate(design.ids):
        idx = by_repo[rid]
        keep = idx[domain[idx]]
        m, n = len(keep), design.size[i]
        xx, yy = X[keep], y[keep]
        if m:
            xx, yy = xx-xx.mean(axis=0), yy-yy.mean()
        factor = frame_mass[i]/n if method=='individual' else pair_mass[i]*m/(n*(n-1))
        scatter, cross = xx.T@xx, xx.T@yy
        gram += (factor/design.pi[i])*scatter
        rhs += (factor/design.pi[i])*cross
        groups.append((xx, yy, factor, len(keep) if is_time else int(np.sum(y[keep])), scatter, cross))
    base = dict(scenario=scenario, estimand=estimand, method=method, score=score, outcome=outcome,
                adjustment='project_FE' + ('+' + '+'.join(controls) if controls else ''),
                issues=int(domain.sum()), projects_total=len(design.ids),
                projects_two_issues=sum(len(g[1])>=2 for g in groups),
                projects_score_variation=sum(g[4][0,0]>1e-16 for g in groups),
                projects_response_variation=sum(bool(len(g[1]) and np.ptp(g[1])>1e-12) for g in groups),
                projects_joint_variation=sum(bool(len(g[1]) and np.ptp(g[1])>1e-12 and g[4][0,0]>1e-16) for g in groups))
    solution = solve(gram, rhs)
    if solution is None:
        return dict(**base,status='score_not_identified'), []
    beta, direction, kept, condition = solution
    scores, within, fractions, details = [], [], [], []
    for i, (xx, yy, factor, positive, scatter, cross) in enumerate(groups):
        n, N, pi = design.size[i], design.population[i], design.pi[i]
        z, e = xx@direction, yy-xx@beta
        h = z*e
        scores.append(factor*h.sum())
        if method=='pairs':
            within.append(pair_variance(z,e,n,N,pair_mass[i]))
        else:
            # 표집 이슈별 선형화 값으로 조건부 분산 계산, 분석 대상 밖 이슈는 0
            sum_squares = h@h - h.sum()**2/n
            within.append((frame_mass[i]**2)*(1-n/N)*(sum_squares/(n-1))/n)
        share = (factor/pi)*(z@z)/direction[0]
        fractions.append(share)
        details.append(dict(scenario=scenario,estimand=estimand,method=method,
                            repo_id=design.ids[i],repo=design.names[i],drawn=int(n),analyzed=len(xx),
                            responses=positive,score_varies=bool(scatter[0,0]>1e-16),
                            response_varies=bool(len(yy) and np.ptp(yy)>1e-12),information_share=share))
    scores, within, fractions = map(np.asarray, (scores,within,fractions))
    if not np.isclose(fractions.sum(),1) or abs(np.sum(scores/design.pi))>1e-7:
        raise ValueError('Invalid score projection or estimating equation')
    upstream = scores @ design.variance_kernel @ scores
    downstream = np.sum(within/design.pi)
    variance = upstream + downstream
    se = math.sqrt(variance) if variance >= 0 else np.nan
    largest = np.argmax(fractions)
    _, _, factor, _, scatter, cross = groups[largest]
    dropped = solve(gram-factor/design.pi[largest]*scatter, rhs-factor/design.pi[largest]*cross)
    critical = stats.norm.ppf(.975)
    row = dict(**base,status='ok' if variance>=0 else 'negative_variance_estimate',parameters=len(kept),
               collinear_controls='|'.join(name for i,name in enumerate(all_x.columns) if i not in kept),
               scaled_design_condition=condition,project_information_ess=1/(fractions@fractions),
               largest_project_info_share=fractions[largest],largest_project=design.names[largest])
    low, high = beta[0]-critical*se, beta[0]+critical*se
    if is_time:
        row.update(estimate_log10=beta[0],se_log10=se,lower_95_log10=low,upper_95_log10=high,
                   geometric_time_ratio=10**beta[0],lower_95_ratio=10**low,upper_95_ratio=10**high,
                   project_design_variance_log10=upstream,issue_design_variance_log10=downstream,
                   omitting_largest_time_ratio=10**dropped[0][0] if dropped is not None else np.nan)
    else:
        row.update(estimate_pp=100*beta[0],se_pp=100*se,lower_95_pp=100*low,upper_95_pp=100*high,
                   project_design_variance_pp2=10000*upstream,issue_design_variance_pp2=10000*downstream,
                   omitting_largest_estimate_pp=100*dropped[0][0] if dropped is not None else np.nan)
    return row, details


def run(args):
    d = load(args)
    design = load_design(args.design_dir,d)
    base = d.excluded.eq(0) & d.dup.eq(0) & d.n_sent.gt(0) & d[B2].notna()
    paired = (base & d.opening_text_recovered.eq(1) & d['opening_'+B2].notna())
    if 'opening_n_sent' in d:
        paired &= numeric(d.opening_n_sent).gt(0)
    if 'opening_excluded' in d:
        paired &= numeric(d.opening_excluded).eq(0)
    if 'opening_dup' in d:
        paired &= numeric(d.opening_dup).eq(0)
    opening_controls = ['opening_'+c if c in TEXT_CONTROLS else c for c in CONTROL]
    if set(opening_controls) <= set(d):
        paired &= d[opening_controls].notna().all(axis=1) & d[CONTROL].notna().all(axis=1)
    specs = [
        ('primary_7d',base,B2,'resp_7d',CONTROL),
        ('project_only_7d',base,B2,'resp_7d',[]),
        ('project_template_7d',base,B2,'resp_7d',['uses_template']),
        ('human_24h',base,B2,'resp_24h',CONTROL),
        ('human_30d',base,B2,'resp_30d',CONTROL),
        ('maintainer_7d',base,B2,'maint_7d',CONTROL),
        ('ridge_7d',base,RIDGE,'resp_7d',CONTROL),
        ('paired_current_7d',paired,B2,'resp_7d',CONTROL),
        ('paired_opening_7d',paired,'opening_'+B2,'resp_7d',CONTROL),
        ('no_edit_timestamp_7d',base & d.last_edited_at.isna(),B2,'resp_7d',CONTROL),
        ('noncontributor_7d',base & d.is_contributor.eq(0),B2,'resp_7d',CONTROL),
    ]
    identity_columns = ['opening_current_title_identical','opening_current_body_identical']
    if set(identity_columns) <= set(d):
        documented_same = d.opening_text_recovered.eq(1)
        for c in identity_columns:
            documented_same = documented_same & numeric(d[c]).eq(1)
        stable = documented_same | (d.opening_text_recovered.eq(0) & d.last_edited_at.isna())
        specs.append(('stable_or_no_edit_record_7d',base&stable,B2,'resp_7d',CONTROL))
    if set(opening_controls) <= set(d):
        specs.append(('paired_opening_controls_7d',paired,'opening_'+B2,'resp_7d',opening_controls))
    if 'resp_ever' in d:
        specs.append(('human_ever',base,B2,'resp_ever',CONTROL))
    rows, projects = [], []
    for name, mask, score, outcome, controls in specs:
        for estimand in ['equal_issue','equal_project']:
            for method in (['individual','pairs'] if name=='primary_7d' else ['individual']):
                result, details = fit(d,design,mask,score,outcome,controls,name,estimand,method)
                rows.append(result)
                projects.extend(details)
    speed = []
    for response_window in ['30d','ever']:
        outcome = 'log_hours_'+response_window
        if outcome not in d:
            continue
        for estimand in ['equal_issue','equal_project']:
            result, details = fit(d,design,base,B2,outcome,CONTROL,
                                  'human_responder_time_'+response_window,estimand,'individual')
            speed.append(result)
            projects.extend(details)
    args.out.mkdir(parents=True,exist_ok=True)
    pd.DataFrame(speed).to_csv(args.out/'speed.csv', index=False)
    write_portable(design, d, args.out/'project_probabilities.json.gz')
    pd.DataFrame(rows).to_csv(args.out/'estimates.csv',index=False)
    pd.DataFrame(projects).to_csv(args.out/'project_diagnostics.csv.gz',index=False,compression='gzip')
    summary = dict(drawn=len(d),projects=len(design.ids),eligible_frame_total_observed_projects=int(design.population.sum()),
                   original_excluded=int(d.excluded.ne(0).sum()),
                   duplicate_after_exclusions=int((d.excluded.eq(0)&d.dup.ne(0)).sum()),
                   no_score_or_sent_after_exclusions_and_duplicates=int((d.excluded.eq(0)&d.dup.eq(0)&
                           (~d.n_sent.gt(0)|d[B2].isna())).sum()),
                   base=int(base.sum()),base_b2_sd=float(d.loc[base,B2].std()),
                   base_reply_unknown=int((base&d.resp_7d.isna()).sum()),
                   base_maintainer_unknown=int((base&d.maint_7d.isna()).sum()),paired_opening_domain=int(paired.sum()),
                   no_edit_timestamp_base=int((base&d.last_edited_at.isna()).sum()),
                   pairwise_project_probabilities=len(design.ids)*(len(design.ids)-1)//2)
    paths = {'frozen_issues':args.issues, 'analysis_features':args.features, 'extended_followup':args.ever}
    summary['sha256'] = {}
    for key,path in paths.items():
        if path is not None:
            with Path(path).open('rb') as file:
                summary['sha256'][key] = hashlib.file_digest(file,'sha256').hexdigest()
    (args.out/'counts.json').write_text(json.dumps(summary,indent=2)+'\n')
    return rows


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--design-dir',type=Path,default=PROBABILITY)
    parser.add_argument('--issues',type=Path,default=PROBABILITY_ISSUES)
    parser.add_argument('--features',type=Path,default=HERE/'features.csv.gz')
    parser.add_argument('--ever',type=Path,help='Optional additional response follow-up CSV')
    parser.add_argument('--out',type=Path,default=HERE/'results'/'weighted')
    run(parser.parse_args())
