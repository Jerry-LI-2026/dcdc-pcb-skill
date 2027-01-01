function results = dcdc_sim(outDir, engine, buckLimit)
%DCDC_SIM Synthetic, averaged DC-DC closed-loop examples. MATLAB R2020b.
%   dcdc_sim('run_a')                 MATLAB, five scenarios
%   dcdc_sim('run_b','simulink')      Also solve with a Simulink block model
%   dcdc_sim('run_c','matlab',4)      Change the buck current command limit
%   Writes a new folder only. The model starts at a regulated operating point.
if nargin < 2, engine = 'matlab'; end
if nargin < 3, buckLimit = 5; end
if ~ischar(engine) || ~any(strcmp(engine,{'matlab','simulink'}))
    error('dcdc:engine','Use ''matlab'' or ''simulink''.');
end
validateattributes(buckLimit,{'numeric'},{'real','scalar','finite','>',1,'<=',10});
useBlocks = strcmp(engine,'simulink');
if useBlocks && (isempty(ver('simulink')) || ~license('test','Simulink'))
    error('dcdc:license','Simulink unavailable. Run with ''matlab'' for a MATLAB-only result.');
end
if ~(ischar(outDir) && isrow(outDir) && ~isempty(strtrim(outDir))) || ...
        isfolder(outDir) || isfile(outDir)
    error('dcdc:output','Supply a new folder path as a character vector.');
end

% Ideal synchronous CCM plant with inductor series resistance, no switching.
p = struct('L',150e-6,'C',470e-6,'r',0.05,'dt',2e-6,'duration',0.025, ...
    'event',0.005,'restore',0.010,'kp',1.2,'ki',500,'kCurrent',1.5);
% Name, boost, Vin, Vref, initial iL, final conductance (0 = keep),
% source voltage dip (V), current command limit (A).
cfg = {'buck_load',    false,24,12,1,1/4,  0,   buckLimit
       'boost_load',   true, 12,24,2,1/12, 0,   6
       'buck_dip',     false,24,12,1,0,    11.6,buckLimit
       'boost_dip',    true, 12,24,2,0,    2.4, 6
       'buck_overload',false,24,12,1,1/1.5,0,   buckLimit};
t = (0:round(p.duration/p.dt))' * p.dt;
traces = cell(size(cfg,1),1);
rows = cell(size(cfg,1),1);
for k = 1:size(cfg,1)
    [key,p.boost,p.vin,p.ref,p.i0,p.g1,p.dip,p.limit] = cfg{k,:};
    p.g0 = p.i0 / p.ref;
    if p.boost
        p.g0 = p.g0 * (p.vin - p.r*p.i0) / p.ref;
    end
    if p.g1 == 0, p.g1 = p.g0; end
    y = solveMatlab(p,t);
    maxDelta = NaN;
    if useBlocks
        other = dcdc_blocks(p);
        if ~isequal(size(y),size(other)) || any(~isfinite(other(:)))
            error('dcdc:blocks','Invalid Simulink output for %s.',key);
        end
        maxDelta = max(abs(y(:)-other(:)));
        if maxDelta > 1e-7
            error('dcdc:mismatch','%s: maximum sample difference %.9g.',key,maxDelta);
        end
        y = other;
    end
    if any(~isfinite(y(:))) || any(y(:,1)<=0) || any(y(:,2)<=0)
        error('dcdc:range','%s left the positive-current model domain.',key);
    end
    traces{k} = array2table([t*1e3,y],'VariableNames', ...
        {'time_ms','out_V','inductor_A','duty','command_A','input_V','load_S'});
    delta = 100 * abs(y(:,1)-p.ref) / p.ref;
    tail = max(delta(t >= p.duration-0.002));
    peak = max(delta(t >= p.event));
    status = 'deviation';
    if tail <= 1 && peak <= 15, status = 'pass'; end
    criterion = 'last 2 ms max abs error <= 1% and post-event max abs error <= 15%';
    rows{k} = table({key},{engine},{status},{criterion},p.vin,p.ref,p.limit, ...
        y(end,1),tail,peak,max(y(:,2)),maxDelta, ...
        'VariableNames',{'key','engine','status','criterion','input_V','target_V',...
        'limit_A','final_V','tail_pct','peak_pct','peak_A','max_sample_delta'});
end
results = vertcat(rows{:});
% Write only after every case and (if selected) every comparison succeeded.
[ok,msg,msgid] = mkdir(outDir);
if ~ok || ~isempty(msgid)
    error('dcdc:mkdir','Cannot create a fresh output directory: %s',msg);
end
for k=1:numel(traces)
    writetable(traces{k},fullfile(outDir,[cfg{k,1} '.csv']));
end
writetable(results,fullfile(outDir,'review.csv'));
disp(results(:,{'key','engine','status','final_V','tail_pct','peak_pct','peak_A'}));
end

function y = solveMatlab(p,t)
% [voltage, inductor current, duty, current command, Vin, conductance]
y = zeros(numel(t),6);
v = p.ref; i = p.i0; z = p.i0;
for n = 1:numel(t)
    vin = p.vin - p.dip*(t(n)>=p.event && t(n)<p.restore);
    g = p.g0;
    if t(n)>=p.event, g = p.g1; end
    e = p.ref - v;
    cmd = min(p.limit,max(0,z+p.kp*e));
    drive = p.kCurrent*(cmd-i)+p.r*i;
    if p.boost
        d = min(0.95,max(0.02,1-(vin-drive)/v));
        vL = vin-(1-d)*v-p.r*i;
        iC = (1-d)*i-g*v;
    else
        d = min(0.95,max(0.02,(v+drive)/vin));
        vL = d*vin-v-p.r*i;
        iC = i-g*v;
    end
    y(n,:) = [v,i,d,cmd,vin,g];
    z = min(p.limit,max(0,z+p.ki*p.dt*e));
    i = i + p.dt/p.L*vL;
    v = v + p.dt/p.C*iC;
end
end
