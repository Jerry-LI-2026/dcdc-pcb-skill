function [a,b] = dcdc_check(folder,engine)
%DCDC_CHECK Run a controlled change and check the expected outcome.
% dcdc_check('demo_run','simulink') or dcdc_check('demo_run','matlab')
if nargin < 2, engine = 'matlab'; end
if ~(ischar(folder) && isrow(folder) && ~isempty(strtrim(folder))) || ...
        isfolder(folder) || isfile(folder)
    error('dcdc:output','Choose a fresh parent directory.');
end
pathA = fullfile(folder,'A');
pathB = fullfile(folder,'B');
a = dcdc_sim(pathA,engine,5);
b = dcdc_sim(pathB,engine,2.5);
assert(isequal(a.key,b.key) && height(a)==5);
assert(isequal(a.criterion,b.criterion));
assert(isequal(a.key(strcmp(a.status,'deviation')),{'buck_overload'}));
assert(isequal(b.key(strcmp(b.status,'deviation')),{'buck_load';'buck_overload'}));
assert(all(strcmp(a.status,'pass') | strcmp(a.status,'deviation')));
assert(all(strcmp(b.status,'pass') | strcmp(b.status,'deviation')));
assert(abs(a.final_V(strcmp(a.key,'buck_load'))-12)<0.01);
assert(abs(b.final_V(strcmp(b.key,'buck_load'))-10)<0.01);
assert(abs(a.final_V(strcmp(a.key,'buck_overload'))-7.5)<0.01);
boost = startsWith(a.key,'boost_');
assert(all(abs(a.final_V(boost)-24)<0.01));
assert(isequal(a.final_V(boost),b.final_V(boost)));
if strcmp(engine,'simulink')
    assert(all([a.max_sample_delta;b.max_sample_delta]<=1e-7));
end
dcdc_plot(pathA,pathB,fullfile(folder,'compare.png'));
fprintf('Expected change verified: buck_load 5 A -> 2.5 A, 12 V -> 10 V (approx).\n');
end
