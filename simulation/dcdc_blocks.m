function y = dcdc_blocks(p)
%DCDC_BLOCKS Build and simulate the same discrete equations with standard blocks.
% Called by dcdc_sim. No existing model is edited or closed.
[~,tag] = fileparts(tempname);
mdl = ['dcdc_' tag];
new_system(mdl);
cleanup = onCleanup(@() close_system(mdl,0));
num = @(x) sprintf('%.17g',x);
dt = num(p.dt);
set_param(mdl,'Solver','FixedStepDiscrete','FixedStep',dt, ...
    'StartTime','0','StopTime',num(p.duration),'ReturnWorkspaceOutputs','on', ...
    'SaveTime','off','SaveOutput','off','SignalLogging','off');

% Two voltage steps form a dip with recovery. The load is conductance in S.
step('Source',p.vin,p.vin-p.dip,p.event,30,35);
step('Recovery',0,p.dip,p.restore,30,115);
step('Load',p.g0,p.g1,p.event,30,200);
block('Math Operations/Sum','Vin',[165 63 200 117],'Inputs','++');
wire('Source','Vin',1);
wire('Recovery','Vin',2);

% Delay outputs are the three states at k. Inputs are states at k+1.
state('Voltage',p.ref,30,320);
state('Current',p.i0,30,430);
state('Integral',p.i0,30,540);
calc('Error',{'Voltage'},[num(p.ref) '-u(1)'],170,300,[]);
calc('Command',{'Integral','Error'},['u(1)+' num(p.kp) '*u(2)'],420,300,[0 p.limit]);
calc('IntegralNext',{'Integral','Error'},['u(1)+' num(p.dt*p.ki) '*u(2)'],420,560,[0 p.limit]);
calc('Drive',{'Command','Current'}, ...
    [num(p.kCurrent) '*(u(1)-u(2))+' num(p.r) '*u(2)'],740,310,[]);
if p.boost
    duty = '1-(u(1)-u(3))/u(2)';
    inductor = 'u(1)-(1-u(3))*u(2)';
    capacitor = '(1-u(3))*u(1)-u(2)*u(4)';
else
    duty = '(u(2)+u(3))/u(1)';
    inductor = 'u(3)*u(1)-u(2)';
    capacitor = 'u(1)-u(2)*u(4)';
end
calc('Duty',{'Vin','Voltage','Drive'},duty,980,240,[0.02 0.95]);
calc('CurrentNext',{'Vin','Voltage','Duty','Current'}, ...
    ['u(4)+' num(p.dt/p.L) '*(' inductor '-' num(p.r) '*u(4))'],1330,390,[]);
calc('VoltageNext',{'Current','Voltage','Duty','Load'}, ...
    ['u(2)+' num(p.dt/p.C) '*(' capacitor ')'],1330,550,[]);
wire('IntegralNext','Integral',1);
wire('CurrentNext','Current',1);
wire('VoltageNext','Voltage',1);

sources = {'Voltage','Current','Duty','Command','Vin','Load'};
mux('Signals',sources,1350,80);
block('Sinks/To Workspace','Log',[1430 65 1560 105], ...
    'VariableName','record','SaveFormat','Array','MaxDataPoints','inf','Decimation','1');
wire('Signals','Log',1);
out = sim(mdl);
y = out.get('record');

    function block(lib,name,position,varargin)
        add_block(['simulink/' lib],[mdl '/' name],'Position',position,varargin{:});
    end
    function wire(from,to,index)
        add_line(mdl,[from '/1'],[to '/' num2str(index)],'autorouting','on');
    end
    function step(name,before,after,at,x,y0)
        block('Sources/Step',name,[x y0 x+65 y0+35],'Time',num(at), ...
            'Before',num(before),'After',num(after),'SampleTime',dt);
    end
    function state(name,init,x,y0)
        block('Discrete/Unit Delay',name,[x y0 x+70 y0+42], ...
            'SampleTime',dt,'InitialCondition',num(init));
    end
    function mux(name,signals,x,y0)
        h = 9*numel(signals);
        block('Signal Routing/Mux',name,[x y0-h x+5 y0+h], ...
            'Inputs',num2str(numel(signals)));
        for j=1:numel(signals)
            wire(signals{j},name,j);
        end
    end
    function calc(name,inputs,expr,x,y0,bounds)
        target = name;
        if ~isempty(bounds), target = [name 'Raw']; end
        block('User-Defined Functions/Fcn',target,[x y0-20 x+150 y0+20],'Expr',expr);
        if numel(inputs)>1
            source = [name 'Mux'];
            mux(source,inputs,x-35,y0);
        else
            source = inputs{1};
        end
        wire(source,target,1);
        if ~isempty(bounds)
            block('Discontinuities/Saturation',name,[x+175 y0-20 x+240 y0+20], ...
                'LowerLimit',num(bounds(1)),'UpperLimit',num(bounds(2)));
            wire(target,name,1);
        end
    end
end
