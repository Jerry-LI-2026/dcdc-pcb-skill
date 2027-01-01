function dcdc_plot(runA,runB,output)
%DCDC_PLOT Compare two synthetic runs in a new PNG, or display a figure.
%   dcdc_plot('run_a','run_b','compare.png')
saveImage = nargin == 3;
if saveImage && (isfile(output) || isfolder(output) || ~endsWith(output,'.png','IgnoreCase',true))
    error('dcdc:figure','Use a new PNG file name.');
end
a = readtable(fullfile(runA,'review.csv'));
b = readtable(fullfile(runB,'review.csv'));
A = readtable(fullfile(runA,'buck_load.csv'));
B = readtable(fullfile(runB,'buck_load.csv'));
boost = readtable(fullfile(runA,'boost_load.csv'));
over = readtable(fullfile(runA,'buck_overload.csv'));
limits = [a.limit_A(strcmp(a.key,'buck_load')), b.limit_A(strcmp(b.key,'buck_load'))];
assert(numel(limits)==2 && isequal(A.time_ms,B.time_ms),'Mismatched inputs.');
colors = [0 .46 .48; .8 .31 .075; .15 .31 .64];
ink = [.08 .18 .25];
fonts = listfonts;
idxFont = find(ismember(fonts,{'微软雅黑','Microsoft YaHei','Noto Sans CJK SC','PingFang SC'}),1);
if isempty(idxFont)
    font = 'Helvetica';
    headline = 'DC-DC    /    Closed-loop response to a load step at 5 ms';
    labels = {'01    Buck   /   24 V to 12 V','02    Buck   /   Inductor current', ...
        '03    Boost   /   12 V to 24 V','04    Buck   /   Overload'};
    units = {'Output (V)','Current (A)'};
    caption = 'Time (ms)     /     Synthetic averaged model     /     Simulated waveforms only';
    limitLabel = '%s   %.3g A limit';
    loadLabel = 'A   %.3g ohm load';
else
    font = fonts{idxFont};
    headline = '双向 DC-DC 闭环响应    /    5 ms 时施加负载阶跃';
    labels = {'01    Buck 降压    /    24 V → 12 V','02    Buck 降压    /    电感电流', ...
        '03    Boost 升压    /    12 V → 24 V','04    Buck 过载    /    限流后输出下跌'};
    units = {'输出电压 (V)','电流 (A)'};
    caption = '时间 (ms)     /     合成参数 · 平均模型仿真，未使用硬件实测数据';
    limitLabel = '%s   电流指令上限 %.3g A';
    loadLabel = 'A   阶跃后负载 %.3g Ω';
end
f = figure('Visible','off','Color','w','Position',[80 80 1250 810], ...
    'Name','DC-DC | Closed-loop simulation','NumberTitle','off');
if saveImage, cleanup = onCleanup(@() close(f)); end
tiled = tiledlayout(f,2,2,'Padding','loose','TileSpacing','loose');
title(tiled,headline, ...
    'FontName',font,'FontSize',19,'Color',ink,'FontWeight','bold');
names = {sprintf(limitLabel,'A',limits(1)),sprintf(limitLabel,'B',limits(2))};
panel(labels{1},units{1},A.time_ms, ...
    [A.out_V B.out_V],names,[1 2]);
panel(labels{2},units{2},A.time_ms, ...
    [A.inductor_A B.inductor_A],names,[1 2]);
panel(labels{3},units{1},boost.time_ms, ...
    boost.out_V,{sprintf(loadLabel,1/boost.load_S(end))},3);
panel(labels{4},units{1},over.time_ms, ...
    over.out_V,{sprintf(loadLabel,1/over.load_S(end))},2);
xlabel(tiled,caption, ...
    'FontName',font,'FontSize',12,'Color',ink);
if saveImage
    set(f,'PaperPositionMode','auto');
    print(f,output,'-dpng','-r144');
else
    set(f,'Visible','on');
end

    function panel(name,units,t,data,labels,idx)
        ax = nexttile(tiled);
        hold(ax,'on');
        for j=1:numel(idx)
            plot(ax,t,data(:,j),'Color',colors(idx(j),:),'LineWidth',2.2, ...
                'DisplayName',labels{j});
        end
        xline(ax,5,'--','Color',[.40 .52 .60],'HandleVisibility','off');
        xlim(ax,[0 25]);
        span = max(max(data(:))-min(data(:)),0.1);
        ylim(ax,[min(data(:))-.15*span, max(data(:))+.24*span]);
        set(ax,'Box','off','XGrid','on','YGrid','on','GridAlpha',0.14, ...
            'FontName',font,'FontSize',11,'XColor',ink,'YColor',ink,'TickDir','out');
        title(ax,name,'FontName',font,'Color',ink,'FontSize',14,'FontWeight','bold');
        ylabel(ax,units);
        legend(ax,'Location','southoutside','Orientation','horizontal','Box','off','FontName',font);
    end
end
