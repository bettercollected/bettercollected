'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';

import { skipToken } from '@reduxjs/toolkit/query/react';

import { pageHoldsGatedQuestion } from '@app/lib/form-ops/new-question-types';
import { pageHasContainers } from '@app/utils/layout-containers';
import { useUndoableDelete } from '@app/lib/hooks/use-undoable-delete';
import { useWorkspacePermissions } from '@app/lib/hooks/use-workspace-permissions';
import { FieldTypes, V2InputFields } from '@app/models/dtos/form';
import { FormSlideLayout } from '@app/models/enums/form';
import { WorkspacePermission } from '@app/models/enums/workspace-permission';
import { JUMP_TARGET_SUBMIT, LogicalOperator, PageJump } from '@app/models/types/form-builder-shared';
import { useActiveFieldComponent, useActiveSlideComponent } from '@app/store/jotai/active-builder-component';
import useFormFieldsAtom from '@app/store/jotai/field-selectors';
import { useFormState } from '@app/store/jotai/form';
import { selectForm } from '@app/store/forms/slice';
import { useAppSelector } from '@app/store/hooks';
import { selectWorkspace } from '@app/store/workspaces/slice';
import { useGetFlowAnalyticsQuery } from '@app/store/redux/form-api';
import { useGetFormSubmissionPathsQuery } from '@app/store/workspaces/api';
import { fieldHasLogic, flowTrafficFromPaths, FlowTraffic, isJumpTargetValid } from '@app/utils/conditional-logic';
import { defaultEnding, endingById, endingLabel, isJumpEndingMissing, jumpEndingId, withEndingIds } from '@app/utils/endings';
import { buildSourceFields, fieldText, newConditionFor, pageLabel, pageTitleOnly } from '@app/views/molecules/form-builder/condition-editor-shared';
import { ToastAction } from '@app/shadcn/components/ui/toast';
import { useToast } from '@app/shadcn/components/ui/use-toast';
import { autosaveStatusLabel, isAutosaveProblem, useAutosaveStatus } from '@app/store/jotai/autosave-status';
import PageJumpEditor from '@app/views/molecules/form-builder/page-jump-editor';
import PropertiesDrawer from '@app/views/organism/form-builder/properties-drawer';
import SlideBuilder from '@app/views/organism/form-builder/slide-builder';
import { AlertTriangle, BarChart3, Copy, LayoutGrid, PencilLine, Plus, Trash2, X } from 'lucide-react';
import { v4 } from 'uuid';

import { Background, BackgroundVariant, BaseEdge, Connection, Controls, Edge, EdgeLabelRenderer, EdgeProps, Handle, MarkerType, MiniMap, Node, NodeProps, Position, ReactFlow, useEdgesState, useNodesState } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useTranslation } from 'react-i18next';

// Deterministic default layout (used when a page has no saved position).
const NODE_W = 300;
const NODE_H = 96;
const GAP_Y = 72;
const COL_X = 120;
const JUMP_COLOR = '#123FC9';
const NEXT_COLOR = '#c2cad9';
// Room around the graph when fitting it in view. A bare number is read as pixels
// since @xyflow/react 13; 8% is what the former `padding: 0.2` gave.
const FIT_VIEW_OPTIONS = { padding: '8%', maxZoom: 1 } as const;

const defaultPos = (k: number) => ({ x: COL_X, y: 40 + k * (NODE_H + GAP_Y) });

/* ----------------------------- custom nodes ------------------------------ */

// Dot styling for the click-to-connect flow: armed dots swell and get a ring.
// The transparent border is a hit-area extender: at fit zoom the visual dot
// shrinks to ~7px on screen — too small a Fitts target for the view's primary
// gesture — so the clickable box is roughly double the visible dot.
const dotStyle = (isArmed: boolean): React.CSSProperties => ({
    background: JUMP_COLOR,
    backgroundClip: 'padding-box',
    border: '6px solid transparent',
    width: isArmed ? 28 : 24,
    height: isArmed ? 28 : 24,
    cursor: 'pointer',
    outline: isArmed ? '2px solid #123FC9' : undefined,
    outlineOffset: isArmed ? 1 : undefined,
    transition: 'all 120ms ease'
});

/** Keyboard parity for the interactive connect dots (Enter/Space = click). */
const dotKeyDown = (handler: () => void) => (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        e.stopPropagation();
        handler();
    }
};

function PageNode({ id, data, selected }: NodeProps<Node<any>>) {
    const { t } = useTranslation('builder');
    return (
        <div
            aria-label={t('FLOW.PAGE_ARIA', { n: data.pageNumber, label: data.label, count: data.questionCount })}
            className={'flex w-[300px] flex-col gap-1 rounded border bg-white px-4 py-3 transition-colors ' + (selected ? 'border-app-primary ring-1 ring-app-primary' : 'border-app-edge-strong hover:border-app-primary-edge')}
        >
            <Handle id="next-in" type="target" position={Position.Top} isConnectable={false} style={{ opacity: 0 }} />
            <Handle
                id="jump-in"
                type="target"
                position={Position.Left}
                role="button"
                tabIndex={0}
                aria-label={t('FLOW.JUMP_INTO', { n: data.pageNumber })}
                style={dotStyle(data.armedMode === 'into')}
                onClick={(e) => {
                    e.stopPropagation();
                    data.onDotClick?.(id, 'in');
                }}
                onKeyDown={dotKeyDown(() => data.onDotClick?.(id, 'in'))}
            />
            {/* Invisible right-side anchor: edges from pages in the same column enter
                here so they bow beside the column instead of crossing it. Users still
                drop connections on the visible left dot. */}
            <Handle id="jump-in-right" type="target" position={Position.Right} isConnectable={false} style={{ opacity: 0, top: '35%' }} />
            <span className="text-black-600 text-[10px] font-semibold uppercase tracking-wide">{t('FLOW.PAGE_N', { n: data.pageNumber })}</span>
            <span className="text-black-900 truncate text-sm font-semibold">{data.label}</span>
            {data.questions?.length > 0 && (
                <div className="flex flex-col gap-0.5">
                    {data.questions.map((q: string, i: number) => (
                        <span key={i} className="text-black-600 truncate text-[11px]">
                            · {q}
                        </span>
                    ))}
                    {data.moreCount > 0 && <span className="text-black-600 text-[11px]">{t('FLOW.MORE', { count: data.moreCount })}</span>}
                </div>
            )}
            <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                <span className="text-black-600">{t('OUTLINE.QUESTIONS_COUNT', { count: data.questionCount })}</span>
                {data.showHideCount > 0 && <span className="text-app-primary-deep bg-app-primary-tint rounded px-1.5 py-[1px] font-medium">{t('FLOW.SHOW_HIDE', { count: data.showHideCount })}</span>}
                {data.containersCount > 0 && (
                    <span className="text-app-primary-deep bg-app-primary-tint rounded px-1.5 py-[1px] font-medium" data-testid="flow-containers-badge">
                        {t('LAYOUT.FLOW_BADGE', { count: data.containersCount })}
                    </span>
                )}
                {data.rulesCount > 0 && (
                    <span className="text-app-primary-deep bg-app-primary-tint rounded px-1.5 py-[1px] font-medium" data-testid="flow-rules-badge">
                        {t('FIELD_RULES.FLOW_BADGE', { count: data.rulesCount })}
                    </span>
                )}
                {data.questionCount === 0 && (
                    <span className="inline-flex items-center gap-0.5 rounded bg-brand-accent-100 px-1.5 py-[1px] font-medium text-brand-olive" title={t('FLOW.EMPTY_PAGE_TITLE')}>
                        <AlertTriangle className="h-3 w-3" /> {t('FLOW.EMPTY_PAGE')}
                    </span>
                )}
                {data.brokenCount > 0 && (
                    <span className="inline-flex items-center gap-0.5 rounded bg-[#FBEFEF] px-1.5 py-[1px] font-medium text-[#C43D3D]">
                        <AlertTriangle className="h-3 w-3" /> {t('FLOW.BROKEN_JUMP')}
                    </span>
                )}
                {data.visits !== undefined && (
                    <span className="text-black-700 bg-app-wash rounded px-1.5 py-[1px] font-semibold" title={t('FLOW.VISITED_TITLE')}>
                        {t('FLOW.VISITED', { visits: data.visits, total: data.totalResponses })}
                    </span>
                )}
                {data.dropOffs > 0 && (
                    <span className="rounded bg-brand-accent-100 px-1.5 py-[1px] font-semibold text-brand-olive" title={t('FLOW.DROPPED_TITLE')}>
                        {t('FLOW.DROPPED', { count: data.dropOffs })}
                    </span>
                )}
            </div>
            <Handle
                id="jump-out"
                type="source"
                position={Position.Right}
                role="button"
                tabIndex={0}
                aria-label={t('FLOW.JUMP_FROM', { n: data.pageNumber })}
                style={dotStyle(data.armedMode === 'from')}
                onClick={(e) => {
                    e.stopPropagation();
                    data.onDotClick?.(id, 'out');
                }}
                onKeyDown={dotKeyDown(() => data.onDotClick?.(id, 'out'))}
            />
            <Handle id="next-out" type="source" position={Position.Bottom} isConnectable={false} style={{ opacity: 0 }} />
        </div>
    );
}

/** The default ending's node; every other ending is `${ENDING_NODE_PREFIX}<id>`. */
const END_NODE = '__end__';
const ENDING_NODE_PREFIX = '__ending__:';
const isEndingNode = (id: string) => id === END_NODE || id.startsWith(ENDING_NODE_PREFIX);

function TerminalNode({ id, data }: NodeProps<Node<any>>) {
    const { t } = useTranslation('builder');
    const isEnd = data.kind === 'end';
    return (
        <div className="bg-app-wash border-app-edge text-black-600 flex w-[300px] flex-col gap-0.5 rounded border px-4 py-3">
            {isEnd && <Handle id="next-in" type="target" position={Position.Top} isConnectable={false} style={{ opacity: 0 }} />}
            {isEnd && (
                <Handle
                    id="jump-in"
                    type="target"
                    position={Position.Left}
                    role="button"
                    tabIndex={0}
                    aria-label={t('FLOW.JUMP_TO_ENDING', { label: data.label })}
                    style={dotStyle(data.armedMode === 'into')}
                    onClick={(e) => {
                        e.stopPropagation();
                        data.onDotClick?.(id, 'in');
                    }}
                    onKeyDown={dotKeyDown(() => data.onDotClick?.(id, 'in'))}
                />
            )}
            {isEnd && <Handle id="jump-in-right" type="target" position={Position.Right} isConnectable={false} style={{ opacity: 0, top: '35%' }} />}
            <span className="text-black-600 text-[10px] font-semibold uppercase tracking-wide">{isEnd ? (data.isDefault ? t('FLOW.DEFAULT_ENDING') : t('FLOW.ENDING')) : t('FLOW.START')}</span>
            <span className="text-black-700 text-sm font-semibold">{data.label}</span>
            {isEnd && data.unreached && <span className="w-fit rounded bg-brand-accent-100 px-1.5 py-[1px] text-[11px] font-medium text-brand-olive">{t('FLOW.NOT_REACHED')}</span>}
            {data.totalResponses !== undefined && (
                <span className="text-black-700 bg-app-wash w-fit rounded px-1.5 py-[1px] text-[11px] font-semibold">
                    {t('FLOW.RESPONSES', { count: data.totalResponses })}
                </span>
            )}
            {!isEnd && <Handle id="next-out" type="source" position={Position.Bottom} isConnectable={false} style={{ opacity: 0 }} />}
        </div>
    );
}

const nodeTypes = { page: PageNode, terminal: TerminalNode };

/**
 * Right-side bracket edge: both endpoints sit on node right edges, so the
 * default bezier flattens into a rail that grazes the pages in between. This
 * draws an explicit outward arc — the bulge grows gently with the vertical
 * span, guaranteeing daylight between the edge and the column.
 */
function BracketEdge({ id, sourceX, sourceY, targetX, targetY, style, markerEnd, label }: EdgeProps) {
    const bulge = 64 + Math.min(Math.abs(targetY - sourceY) * 0.14, 96);
    const path = `M ${sourceX} ${sourceY} C ${sourceX + bulge} ${sourceY}, ${targetX + bulge} ${targetY}, ${targetX} ${targetY}`;
    // Cubic midpoint (t = 0.5): x = (P0x + 3·P1x + 3·P2x + P3x) / 8
    const labelX = (sourceX + targetX) / 2 + bulge * 0.75;
    const labelY = (sourceY + targetY) / 2;
    return (
        <>
            <BaseEdge id={id} path={path} style={style} markerEnd={markerEnd} />
            {label != null && label !== '' && (
                <EdgeLabelRenderer>
                    <div
                        className="nodrag nopan pointer-events-none absolute rounded-md border bg-white px-1.5 py-0.5 text-[11px] font-semibold"
                        style={{ transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`, color: JUMP_COLOR, borderColor: '#BFD0FF' }}
                    >
                        {label}
                    </div>
                </EdgeLabelRenderer>
            )}
        </>
    );
}

const edgeTypes = { bracket: BracketEdge };

/* ------------------------------- flow view ------------------------------- */

export default function FlowView({ onClose }: { onClose?: () => void }) {
    const { formFields, addSlide, duplicateSlide, updateSlideJumps, updateSlidePosition, clearSlidePositions } = useFormFieldsAtom();
    const { deletePage } = useUndoableDelete();
    const { setActiveSlideComponent } = useActiveSlideComponent();
    const { setActiveFieldComponent } = useActiveFieldComponent();
    const { toast } = useToast();
    const { t: tBuilder } = useTranslation('builder');
    const { autosaveStatus } = useAutosaveStatus();

    const slides = formFields || [];
    const slideIds = useMemo(() => new Set(slides.map((s) => s.id)), [slides]);
    // Endings are terminal nodes: the default one is the end of the linear
    // spine (and of plain "submit" jumps); each other one is reached by the
    // jumps that name it.
    const { formState } = useFormState();
    const endings = useMemo(() => withEndingIds(formState.thankyouPage?.length ? formState.thankyouPage : [{}]), [formState.thankyouPage]);
    const mainEnding = defaultEnding(endings);
    const endingNodeId = (endingId: string | undefined) => (!endingId || endingId === mainEnding?.id ? END_NODE : `${ENDING_NODE_PREFIX}${endingId}`);
    // Where a jump's edge ends: a page, an ending's node, or null when broken.
    const jumpTargetNode = (jump: PageJump): string | null => {
        if (!isJumpTargetValid(jump.target, slideIds) || isJumpEndingMissing(jump, endings)) return null;
        return jump.target === JUMP_TARGET_SUBMIT ? endingNodeId(jumpEndingId(jump)) : jump.target;
    };
    const endingIndexOfNode = (nodeId: string) => (nodeId === END_NODE ? endings.indexOf(mainEnding!) : endings.findIndex((e) => `${ENDING_NODE_PREFIX}${e.id}` === nodeId));
    const endingNodeName = (nodeId: string) => {
        const index = endingIndexOfNode(nodeId);
        return endingLabel(endings[index], index, endings.length);
    };

    // Insights: the server replays each submission through the SAME jump
    // evaluator the responder uses and sends only its path (pages, jumps
    // taken, ending reached), never the answers; we paint the counts on nodes
    // and edges. Each autosave refetches, so the counts follow rule edits.
    // Without response.read there are no counts; without analytics.read no
    // drop-offs: those requests are not made rather than refused.
    const [showInsights, setShowInsights] = useState(false);
    const workspace = useAppSelector(selectWorkspace);
    const standardForm = useAppSelector(selectForm);
    const { can, newQuestionTypesEnabled, addressQuestionEnabled, signatureQuestionEnabled, layoutContainersEnabled } = useWorkspacePermissions();
    const insightsTarget = !showInsights || !workspace?.id || !standardForm?.formId ? null : { workspaceId: workspace.id, formId: standardForm.formId };
    const { data: paths, isFetching: pathsFetching } = useGetFormSubmissionPathsQuery(insightsTarget ? { ...insightsTarget, savedAt: autosaveStatus.savedAt } : skipToken, {
        skip: !can(WorkspacePermission.RESPONSE_READ)
    });
    // "Loading…" only before the first counts; a refetch after a save keeps them.
    const insightsLoading = pathsFetching && !paths;
    const traffic: FlowTraffic | null = useMemo(() => (showInsights && Array.isArray(paths) ? flowTrafficFromPaths(paths) : null), [showInsights, paths]);
    // Anonymous navigation events → where responders went dark (drop-off).
    const { data: flowAnalytics } = useGetFlowAnalyticsQuery(insightsTarget ?? skipToken, {
        skip: !can(WorkspacePermission.ANALYTICS_READ)
    });
    const [selectedId, setSelectedId] = useState<string | null>(null);
    const selectedIndex = slides.findIndex((s) => s.id === selectedId);
    const selectedSlide = selectedIndex >= 0 ? slides[selectedIndex] : undefined;
    // A copy of a page with a time, day or currency question holds new ones: not while the server does not take them.
    // (a page with layout containers cannot be copied either while the server does not take them)
    const copyBlockedByLayout = !layoutContainersEnabled && pageHasContainers(selectedSlide);
    const cannotCopyPage = copyBlockedByLayout || pageHoldsGatedQuestion(selectedSlide, { newQuestionTypes: newQuestionTypesEnabled, addressQuestion: addressQuestionEnabled, signatureQuestion: signatureQuestionEnabled });

    // Click-to-connect: click a right dot to start a jump FROM that page (then
    // click any destination node), or a left dot to start one INTO it (then
    // click the source page). Esc or clicking empty canvas cancels. The handler
    // lives in a ref so node data can stay referentially simple.
    const [armed, setArmed] = useState<{ mode: 'from' | 'into'; id: string } | null>(null);
    const dotClickRef = useRef<(nodeId: string, side: 'in' | 'out') => void>(() => {});

    // Page-editor overlay (double-click / "Edit content") — edit a page without
    // leaving the flow. Reuses the builder's SlideBuilder + PropertiesDrawer.
    const [overlayId, setOverlayId] = useState<string | null>(null);
    const overlayIndex = slides.findIndex((s) => s.id === overlayId);
    const overlaySlide = overlayIndex >= 0 ? slides[overlayIndex] : undefined;

    // Same measured-scale approach as the main editor: the slide lays out at
    // its true 1440×810 design size and is scaled to fit the overlay's mat,
    // with the wrapper sized to the visual card so centring is exact. (The
    // old window-arithmetic version left the sheet off-centre in dead space.)
    const SLIDE_W = 1440;
    const SLIDE_H = 810;
    const overlayMatRef = useRef<HTMLDivElement>(null);
    const [overlayScale, setOverlayScale] = useState(0.5);
    useEffect(() => {
        const mat = overlayMatRef.current;
        if (!mat) return;
        const compute = () => {
            const cs = getComputedStyle(mat);
            const availableWidth = mat.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
            const availableHeight = mat.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
            // Uncapped: on large screens the sheet fills the overlay mat.
            setOverlayScale(Math.min(availableWidth / SLIDE_W, availableHeight / SLIDE_H));
        };
        compute();
        const observer = new ResizeObserver(compute);
        observer.observe(mat);
        return () => observer.disconnect();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [overlayId]);

    /* ------------ derive nodes/edges from the form model ------------ */

    // One terminal node per ending: the default one under the last page,
    // the others in a row beside it.
    const endingNodes = (): Node[] => {
        const others = endings.filter((e) => e !== mainEnding);
        const reached = new Set<string>();
        slides.forEach((slide) => ((slide.properties?.jumps as PageJump[] | undefined) ?? []).forEach((j) => j?.conditions?.length && jumpEndingId(j) && reached.add(jumpEndingId(j)!)));
        // Insights: submissions that ended on each ending (the default one
        // also takes plain submits and jumps to endings that are gone).
        const visitsOf = (ending: (typeof endings)[number]) => {
            if (!traffic) return undefined;
            if (ending !== mainEnding) return traffic.endingVisits.get(ending.id!) ?? 0;
            let total = 0;
            traffic.endingVisits.forEach((count, id) => {
                if (!id || id === mainEnding?.id || !endingById(endings, id)) total += count;
            });
            return total;
        };

        return [mainEnding, ...others].filter(Boolean).map((ending, k) => {
            const nodeId = k === 0 ? END_NODE : `${ENDING_NODE_PREFIX}${ending!.id}`;
            const index = endings.indexOf(ending!);
            return {
                id: nodeId,
                type: 'terminal',
                position: { x: COL_X + k * (NODE_W + 48), y: defaultPos(slides.length + 1).y },
                data: {
                    kind: 'end',
                    label: endingLabel(ending, index, endings.length),
                    isDefault: k === 0 && endings.length > 1,
                    unreached: k > 0 && !reached.has(ending!.id!),
                    totalResponses: visitsOf(ending!),
                    armedMode: armed?.id === nodeId ? armed.mode : undefined,
                    onDotClick: (nid: string, side: 'in' | 'out') => dotClickRef.current?.(nid, side)
                },
                deletable: false
            } as Node;
        });
    };

    const buildNodes = useCallback((): Node[] => {
        const pageNodes: Node[] = slides.map((slide, i) => ({
            id: slide.id,
            type: 'page',
            position: (slide.properties?.position as { x: number; y: number } | undefined) ?? defaultPos(i + 1),
            data: {
                label: pageTitleOnly(slide, i),
                pageNumber: i + 1,
                questionCount: slide.properties?.fields?.length ?? 0,
                // The first question names the node; the next two are listed under it.
                questions: (slide.properties?.fields ?? []).slice(1, 3).map((f) => fieldText(f)),
                moreCount: Math.max(0, (slide.properties?.fields?.length ?? 0) - 3),
                showHideCount: slide.properties?.fields?.filter((f) => fieldHasLogic(f)).length ?? 0,
                containersCount: slide.properties?.containers?.length ?? 0,
                rulesCount: (slide.properties?.fields ?? []).reduce((count, f) => count + ((f.properties?.rules?.length ?? 0) > 0 ? 1 : 0) + (f.properties?.fields ?? []).filter((child) => (child.properties?.rules?.length ?? 0) > 0).length, 0),
                brokenCount: ((slide.properties?.jumps as PageJump[] | undefined) ?? []).filter((j) => j?.conditions?.length && !jumpTargetNode(j)).length,
                visits: traffic ? traffic.nodeVisits.get(slide.id) ?? 0 : undefined,
                totalResponses: traffic?.total,
                dropOffs: showInsights ? flowAnalytics?.dropOffs?.[slide.id] ?? 0 : undefined,
                armedMode: armed?.id === slide.id ? armed.mode : undefined,
                onDotClick: (nid: string, side: 'in' | 'out') => dotClickRef.current?.(nid, side)
            }
        }));
        return [
            { id: '__welcome__', type: 'terminal', position: defaultPos(0), data: { kind: 'welcome', label: tBuilder('FLOW.WELCOME'), totalResponses: traffic?.total }, deletable: false },
            ...pageNodes.map((n) => ({ ...n, deletable: false })), // deletion goes through the panel (with cleanup), not the Delete key
            ...endingNodes()
        ];
    }, [slides, slideIds, traffic, armed, flowAnalytics, showInsights, endings, tBuilder]);

    const buildEdges = useCallback((): Edge[] => {
        const edges: Edge[] = [];
        // Implicit linear spine: welcome → p1 → … → end. Not stored, not deletable.
        const chain = ['__welcome__', ...slides.map((s) => s.id), END_NODE];
        chain.slice(0, -1).forEach((from, i) => {
            const count = traffic ? traffic.nextTraversals.get(from) ?? 0 : undefined;
            edges.push({
                id: `next-${i}`,
                source: from,
                target: chain[i + 1],
                sourceHandle: 'next-out',
                targetHandle: 'next-in',
                deletable: false,
                selectable: false,
                focusable: false,
                label: count !== undefined ? String(count) : undefined,
                labelStyle: { fill: '#667085', fontSize: 11, fontWeight: 600 },
                labelBgStyle: { fill: '#ffffff', stroke: NEXT_COLOR },
                labelBgPadding: [5, 2] as [number, number],
                labelBgBorderRadius: 6,
                style: { stroke: NEXT_COLOR, strokeWidth: count ? Math.min(1.5 + (3 * count) / Math.max(traffic!.total, 1), 4.5) : 1.5 },
                markerEnd: { type: MarkerType.ArrowClosed, color: NEXT_COLOR, width: 16, height: 16 }
            });
        });
        // Jump edges (only valid targets draw; broken ones surface as a node badge).
        // Routing: same-column (or leftward) targets are entered from the RIGHT so
        // the edge bows beside the column instead of crossing pages; only targets
        // laid out clearly to the right are entered from the left (straight shot).
        const indexById = new Map(slides.map((s, i) => [s.id, i]));
        const posOf = (id: string): { x: number; y: number } => {
            if (id === END_NODE) return defaultPos(slides.length + 1);
            if (id.startsWith(ENDING_NODE_PREFIX)) {
                const k = endings.filter((e) => e !== mainEnding).findIndex((e) => `${ENDING_NODE_PREFIX}${e.id}` === id) + 1;
                return { x: COL_X + k * (NODE_W + 48), y: defaultPos(slides.length + 1).y };
            }
            const idx = indexById.get(id) ?? 0;
            return (slides[idx]?.properties?.position as { x: number; y: number } | undefined) ?? defaultPos(idx + 1);
        };
        slides.forEach((slide, sIdx) => {
            ((slide.properties?.jumps as PageJump[] | undefined) ?? []).forEach((jump, jIdx) => {
                const targetId = jump?.conditions?.length ? jumpTargetNode(jump) : null;
                if (!targetId) return;
                const c = jump.conditions[0];
                const count = traffic ? traffic.jumpTraversals.get(`${slide.id}:${jIdx}`) ?? 0 : undefined;
                const base = `${c?.value !== '' && c?.value != null ? `= “${c.value}”` : c?.comparison ? tBuilder(`FLOW.CMP.${c.comparison}`, { defaultValue: c.comparison.toLowerCase().replace(/_/g, ' ') }) : ''}${jump.conditions.length > 1 ? ` +${jump.conditions.length - 1}` : ''}`;
                const targetClearlyRight = posOf(targetId).x > posOf(slide.id).x + NODE_W * 0.75;
                edges.push({
                    id: `jump-${slide.id}-${jIdx}`,
                    type: targetClearlyRight ? undefined : 'bracket',
                    source: slide.id,
                    target: targetId,
                    sourceHandle: 'jump-out',
                    targetHandle: targetClearlyRight ? 'jump-in' : 'jump-in-right',
                    label: count !== undefined ? `${base} · ${count}` : base,
                    data: { slideId: slide.id, slideIndex: sIdx, jumpIndex: jIdx },
                    deletable: true,
                    style: { stroke: JUMP_COLOR, strokeWidth: count ? Math.min(1.75 + (3 * count) / Math.max(traffic!.total, 1), 4.75) : 1.75 },
                    labelStyle: { fill: JUMP_COLOR, fontSize: 11, fontWeight: 600 },
                    labelBgStyle: { fill: '#ffffff', stroke: '#BFD0FF' },
                    labelBgPadding: [6, 3] as [number, number],
                    labelBgBorderRadius: 6,
                    markerEnd: { type: MarkerType.ArrowClosed, color: JUMP_COLOR, width: 18, height: 18 }
                });
            });
        });
        return edges;
    }, [slides, slideIds, traffic, endings, tBuilder]);

    const [nodes, setNodes, onNodesChange] = useNodesState(buildNodes());
    const [edges, setEdges, onEdgesChange] = useEdgesState(buildEdges());

    // Re-derive whenever the form model changes (pages/jumps/positions/labels).
    const modelSignature = useMemo(
        () =>
            JSON.stringify(
                [
                    slides.map((s, i) => [s.id, pageLabel(s, i), s.properties?.fields?.length, s.properties?.position, s.properties?.jumps, s.properties?.containers?.length, s.properties?.fields?.map((f) => !!f.properties?.logic), s.properties?.fields?.map((f) => [f.properties?.rules?.length ?? 0, f.properties?.fields?.map((child) => child.properties?.rules?.length ?? 0)])]),
                    endings.map((e) => [e.id, e.name, e.isDefault])
                ]
            ),
        [slides, endings]
    );
    useEffect(() => {
        setNodes(buildNodes());
        // Edges one frame later: React Flow silently DROPS edges whose source/
        // target handles aren't mounted yet, and same-tick node+edge updates
        // intermittently lose that race — leaving the whole graph unlinked
        // until something else touches the edges array.
        const frame = requestAnimationFrame(() => setEdges(buildEdges()));
        return () => cancelAnimationFrame(frame);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [modelSignature, traffic, armed, flowAnalytics, showInsights, tBuilder]);

    /* ------------------------------ actions ------------------------------ */

    const selectSlide = (slideId: string | null) => {
        setSelectedId(slideId);
        const idx = slides.findIndex((s) => s.id === slideId);
        // Keep the builder's active slide in sync so PageJumpEditor edits the right page.
        if (idx >= 0) setActiveSlideComponent({ id: slideId!, index: idx });
    };

    const openPageEditor = (slideId: string) => {
        selectSlide(slideId);
        setActiveFieldComponent(null);
        setOverlayId(slideId);
    };

    // Shared by drag-to-connect and click-to-connect.
    const createJump = useCallback(
        (sourceId: string, rawTargetId: string) => {
            if (!sourceId || !rawTargetId || sourceId === rawTargetId) return;
            const sIdx = slides.findIndex((s) => s.id === sourceId);
            if (sIdx < 0) return;
            // An ending's node: submit and show it (the default one needs no id).
            const endingIndex = isEndingNode(rawTargetId) ? endingIndexOfNode(rawTargetId) : -1;
            if (isEndingNode(rawTargetId) && endingIndex < 0) return;
            const target = isEndingNode(rawTargetId) ? JUMP_TARGET_SUBMIT : rawTargetId;
            const endingId = rawTargetId === END_NODE ? undefined : endings[endingIndex]?.id;
            if (target !== JUMP_TARGET_SUBMIT && !slides.some((s) => s.id === target)) return;
            const jumps = ((slides[sIdx].properties?.jumps as PageJump[] | undefined) ?? []).slice();
            if (jumps.some((j) => j.target === target && jumpEndingId(j) === endingId && !j.conditions?.length)) return; // avoid stacking empty duplicates
            const sources = buildSourceFields(slides, (_sl, i, f) => i <= sIdx && V2InputFields.includes(f.type));
            jumps.push({ operator: LogicalOperator.AND, conditions: [newConditionFor(sources)], target, ...(endingId ? { endingId } : {}) });
            updateSlideJumps(sIdx, jumps);
            // Open the panel on the source page so the creator completes the condition.
            selectSlide(sourceId);
        },
        // eslint-disable-next-line react-hooks/exhaustive-deps
        [slides, endings]
    );

    const onConnect = useCallback(
        (conn: Connection) => {
            if (conn.sourceHandle !== 'jump-out' || conn.targetHandle !== 'jump-in') return;
            if (conn.source && conn.target) createJump(conn.source, conn.target);
        },
        [createJump]
    );

    dotClickRef.current = (nodeId, side) => {
        if (side === 'out') {
            if (armed?.mode === 'into' && armed.id !== nodeId) {
                createJump(nodeId, armed.id);
                setArmed(null);
                return;
            }
            setArmed(armed?.mode === 'from' && armed.id === nodeId ? null : { mode: 'from', id: nodeId });
        } else {
            if (armed?.mode === 'from' && armed.id !== nodeId) {
                createJump(armed.id, nodeId);
                setArmed(null);
                return;
            }
            setArmed(armed?.mode === 'into' && armed.id === nodeId ? null : { mode: 'into', id: nodeId });
        }
    };
    useEffect(() => {
        if (!armed) return;
        const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setArmed(null);
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [armed]);

    // Escape closes the page-editor overlay (matching the backdrop click).
    useEffect(() => {
        if (!overlayId) return;
        const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOverlayId(null);
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [overlayId]);
    const armedName = armed ? (isEndingNode(armed.id) ? endingNodeName(armed.id) : tBuilder('FLOW.PAGE_N', { n: (slides.findIndex((s) => s.id === armed.id) ?? 0) + 1 })) : null;

    const onEdgesDelete = useCallback(
        (deleted: Edge[]) => {
            // Group removed jump indexes per slide, then filter each slide's jumps once.
            const bySlide = new Map<number, Set<number>>();
            deleted.forEach((e) => {
                const d = e.data as { slideIndex?: number; jumpIndex?: number } | undefined;
                if (d?.slideIndex === undefined || d?.jumpIndex === undefined) return;
                if (!bySlide.has(d.slideIndex)) bySlide.set(d.slideIndex, new Set());
                bySlide.get(d.slideIndex)!.add(d.jumpIndex);
            });
            if (!bySlide.size) return;
            // Snapshot before removal — a jump can carry several conditions, so a
            // keystroke shouldn't silently discard work that took time to build.
            const removedRules: Array<{ slideIndex: number; jumps: PageJump[] }> = [];
            bySlide.forEach((jumpIdxs, slideIndex) => {
                const before = (slides[slideIndex]?.properties?.jumps as PageJump[] | undefined) ?? [];
                removedRules.push({ slideIndex, jumps: before.filter((_, i) => jumpIdxs.has(i)) });
                const jumps = before.filter((_, i) => !jumpIdxs.has(i));
                updateSlideJumps(slideIndex, jumps.length ? jumps : undefined);
            });
            const removedCount = removedRules.reduce((n, r) => n + r.jumps.length, 0);
            toast({
                description: tBuilder('FLOW.JUMPS_REMOVED', { count: removedCount }),
                duration: 8000,
                action: (
                    <ToastAction
                        altText={tBuilder('FLOW.UNDO_REMOVE')}
                        onClick={() => {
                            removedRules.forEach(({ slideIndex, jumps }) => {
                                const current = ((slides[slideIndex]?.properties?.jumps as PageJump[] | undefined) ?? []).slice();
                                updateSlideJumps(slideIndex, [...current, ...jumps]);
                            });
                        }}
                    >
                        {tBuilder('FLOW.UNDO')}
                    </ToastAction>
                )
            });
        },
        // eslint-disable-next-line react-hooks/exhaustive-deps
        [slides]
    );

    const addPage = () => {
        const id = v4();
        addSlide(
            {
                id,
                index: slides.length,
                type: FieldTypes.SLIDE,
                properties: { layout: FormSlideLayout.SINGLE_COLUMN_NO_BACKGROUND, fields: [] }
            },
            slides.length
        );
        setSelectedId(id);
    };

    return (
        <div className="relative flex h-full w-full flex-col bg-white">
            {/* header */}
            <div className="border-b-app-edge flex items-center justify-between border-b px-6 py-3">
                <div>
                    <div className="text-black-900 text-base font-semibold">{tBuilder('FLOW.TITLE')}</div>
                    {/* aria-live: screen readers announce entering/leaving connect mode */}
                    <div aria-live="polite">
                        {armed ? (
                            <div className="text-app-primary-deep text-xs font-medium">
                                {armed.mode === 'from' ? tBuilder('FLOW.CREATING_FROM', { name: armedName }) : tBuilder('FLOW.CREATING_INTO', { name: armedName })} · {tBuilder('FLOW.ESC_CANCEL')}
                            </div>
                        ) : (
                            <div className="text-black-600 text-xs">{tBuilder('FLOW.HINT')}</div>
                        )}
                    </div>
                </div>
                <div className="flex items-center gap-2">
                    {/* The navbar's save indicator is hidden while Flow is fullscreen —
                        carry the same reassurance here. */}
                    {autosaveStatus.state !== 'idle' && (
                        <span aria-live="polite" className={'mr-1 whitespace-nowrap text-xs font-medium ' + (isAutosaveProblem(autosaveStatus.state) ? 'text-brand-olive' : 'text-black-600')}>
                            {autosaveStatusLabel(autosaveStatus.state, tBuilder)}
                        </span>
                    )}
                    {/* Two instruments, labelled apart: node/edge counts replay the
                        SUBMITTED responses (all-time), while journey tracking counts
                        anonymous page-to-page sessions — including people who never
                        submitted, and only since flow analytics was enabled. Shown
                        unlabelled they read as the same number disagreeing. */}
                    {showInsights && (traffic?.total ?? 0) > 0 && (
                        <span className="text-black-600 mr-1 text-xs" title={tBuilder('FLOW.TOTAL_TITLE')}>
                            <span className="font-semibold">{traffic!.total}</span> {tBuilder('FLOW.RESPONSES_WORD', { count: traffic!.total })}
                        </span>
                    )}
                    {showInsights && flowAnalytics && flowAnalytics.totalSessions > 0 && (
                        <span className="text-black-600 mr-1 text-xs" title={tBuilder('FLOW.JOURNEYS_TITLE')}>
                            {tBuilder('FLOW.JOURNEYS', { started: flowAnalytics.totalSessions, finished: flowAnalytics.submittedSessions })}
                        </span>
                    )}
                    {showInsights && !insightsLoading && traffic?.total === 0 && (!flowAnalytics || flowAnalytics.totalSessions === 0) && <span className="text-black-600 mr-1 text-xs">{tBuilder('FLOW.NO_RESPONSES')}</span>}
                    <button
                        onClick={() => setShowInsights((v) => !v)}
                        title={tBuilder('FLOW.INSIGHTS_TITLE')}
                        className={
                            'flex items-center gap-1 rounded-md border px-2.5 py-1.5 text-xs font-medium ' +
                            (showInsights ? 'border-app-primary bg-app-primary-tint text-app-primary-deep' : 'border-app-edge text-black-700 hover:border-app-primary hover:text-app-primary-deep')
                        }
                    >
                        <BarChart3 className="h-3.5 w-3.5" /> {insightsLoading ? tBuilder('FLOW.LOADING') : tBuilder('FLOW.INSIGHTS')}
                    </button>
                    <button onClick={addPage} className="border-app-edge text-black-700 hover:border-app-primary hover:text-app-primary-deep flex items-center gap-1 rounded-md border px-2.5 py-1.5 text-xs font-medium">
                        <Plus className="h-3.5 w-3.5" /> {tBuilder('FLOW.ADD_PAGE')}
                    </button>
                    <button onClick={() => clearSlidePositions()} title={tBuilder('FLOW.RESET_LAYOUT')} className="border-app-edge text-black-700 hover:border-app-primary hover:text-app-primary-deep flex items-center gap-1 rounded-md border px-2.5 py-1.5 text-xs font-medium">
                        <LayoutGrid className="h-3.5 w-3.5" /> {tBuilder('FLOW.AUTO_ARRANGE')}
                    </button>
                    <button aria-label={tBuilder('FLOW.CLOSE')} onClick={onClose} className="text-black-600 hover:text-black-900 ml-2 rounded-md p-1">
                        <X className="h-5 w-5" />
                    </button>
                </div>
            </div>

            <div className="flex min-h-0 flex-1">
                {/* canvas */}
                <div className="h-full min-w-0 flex-1">
                    <ReactFlow
                        nodes={nodes}
                        edges={edges}
                        nodeTypes={nodeTypes}
                        edgeTypes={edgeTypes}
                        onNodesChange={onNodesChange}
                        onEdgesChange={onEdgesChange}
                        onConnect={onConnect}
                        onEdgesDelete={onEdgesDelete}
                        onNodeClick={(_, node) => {
                            if (armed) {
                                // Complete the click-to-connect on any valid node body.
                                if (armed.mode === 'from' && node.id !== armed.id && (node.type === 'page' || isEndingNode(node.id))) createJump(armed.id, node.id);
                                else if (armed.mode === 'into' && node.type === 'page' && node.id !== armed.id) createJump(node.id, armed.id);
                                setArmed(null);
                                return;
                            }
                            selectSlide(node.type === 'page' ? node.id : null);
                        }}
                        onNodeDoubleClick={(_, node) => {
                            if (node.type === 'page') openPageEditor(node.id);
                        }}
                        onEdgeClick={(_, edge) => {
                            const slideId = (edge.data as { slideId?: string } | undefined)?.slideId;
                            if (slideId) selectSlide(slideId);
                        }}
                        onNodeDragStop={(_, node) => {
                            const idx = slides.findIndex((s) => s.id === node.id);
                            if (idx >= 0) updateSlidePosition(idx, { x: node.position.x, y: node.position.y });
                        }}
                        onPaneClick={() => {
                            setSelectedId(null);
                            setArmed(null);
                        }}
                        fitView
                        fitViewOptions={FIT_VIEW_OPTIONS}
                        // Re-fit once node heights are actually measured — the mount-time
                        // fitView uses estimated sizes, which left the Start node clipped
                        // under the header on open.
                        onInit={(instance) => {
                            window.requestAnimationFrame(() => instance.fitView(FIT_VIEW_OPTIONS));
                        }}
                        // The app has no dark theme; @xyflow/react 13 follows the system colour scheme unless told otherwise.
                        forceColorMode="light"
                        proOptions={{ hideAttribution: false }}
                        deleteKeyCode={['Backspace', 'Delete']}
                        connectOnClick={false}
                    >
                        <Background variant={BackgroundVariant.Dots} gap={22} size={1.5} color="#d6dce8" />
                        <Controls showInteractive={false} />
                        {/* A minimap earns its canvas space only once the graph outgrows
                            the viewport — for a handful of nodes it reads as a broken
                            placeholder box. */}
                        {nodes.length > 8 && <MiniMap pannable zoomable className="h-[110px]! w-[150px]!" nodeColor={() => '#D0D5DD'} maskColor="rgba(233, 238, 245, 0.65)" />}
                    </ReactFlow>
                </div>

                {/* side panel */}
                <div className="border-l-app-edge flex h-full w-[340px] shrink-0 flex-col overflow-y-auto border-l bg-white">
                    {selectedSlide ? (
                        <>
                            <div className="border-b-app-edge flex flex-col gap-2 border-b px-4 py-4">
                                <div>
                                    <div className="text-black-600 text-[10px] font-semibold uppercase tracking-wide">{tBuilder('FLOW.PAGE_N', { n: selectedIndex + 1 })}</div>
                                    {/* The canvas card may truncate the question; the panel is
                                        where the full text belongs — wrap, don't clip. */}
                                    <div className="text-black-900 wrap-break-word text-sm font-semibold leading-snug">{pageTitleOnly(selectedSlide, selectedIndex)}</div>
                                </div>
                                <div className="flex items-center gap-2">
                                    <button onClick={() => openPageEditor(selectedSlide.id)} className="bg-app-action hover:bg-app-action-hover active:bg-app-action-pressed key-edge [--key-edge:var(--app-action-pressed,var(--color-action-pressed))] flex items-center gap-1 rounded px-2.5 py-1.5 text-xs font-medium text-white">
                                        <PencilLine className="h-3.5 w-3.5" /> {tBuilder('FLOW.EDIT_CONTENT')}
                                    </button>
                                    <button
                                        disabled={cannotCopyPage}
                                        title={copyBlockedByLayout ? tBuilder('LAYOUT.CANNOT_COPY') : cannotCopyPage ? tBuilder('NEW_TYPES.CANNOT_COPY') : undefined}
                                        onClick={() => {
                                            const newId = duplicateSlide(selectedIndex);
                                            if (newId) setSelectedId(newId);
                                        }}
                                        className="border-app-edge text-black-700 hover:border-app-primary flex items-center gap-1 rounded-md border px-2.5 py-1.5 text-xs font-medium disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:border-app-edge"
                                    >
                                        <Copy className="h-3.5 w-3.5" /> {tBuilder('FLOW.DUPLICATE')}
                                    </button>
                                    <button
                                        onClick={() => {
                                            deletePage(selectedIndex);
                                            setSelectedId(null);
                                        }}
                                        className="ml-auto flex items-center gap-1 rounded-md border border-[#EFD2D2] px-2.5 py-1.5 text-xs font-medium text-[#C43D3D] hover:bg-[#FBEFEF]"
                                    >
                                        <Trash2 className="h-3.5 w-3.5" /> {tBuilder('FLOW.DELETE')}
                                    </button>
                                </div>
                            </div>
                            {/* The existing jump editor operates on the builder-active slide, which selectSlide keeps in sync. */}
                            <PageJumpEditor />
                        </>
                    ) : (
                        <div className="text-black-600 flex h-full flex-col items-center justify-center gap-2 px-8 text-center text-xs">
                            <span className="text-black-700 text-sm font-medium">{tBuilder('FLOW.NOTHING_SELECTED')}</span>
                            {tBuilder('FLOW.NOTHING_SELECTED_HINT')}
                        </div>
                    )}
                </div>
            </div>

            {/* Page-editor overlay — edit content without leaving the flow */}
            {overlaySlide && (
                <div role="dialog" aria-modal="true" aria-label={tBuilder('FLOW.EDIT_PAGE', { n: overlayIndex + 1 })} className="absolute inset-0 z-30 flex flex-col bg-black/40 p-5" onClick={() => setOverlayId(null)}>
                    <div className="flex min-h-0 flex-1 overflow-hidden rounded bg-white shadow-large" onClick={(e) => e.stopPropagation()}>
                        <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden">
                            <div className="border-b-app-edge flex items-center justify-between gap-4 border-b bg-white px-4 py-2.5">
                                <div className="min-w-0">
                                    <div className="text-black-600 text-[10px] font-semibold uppercase tracking-wide">{tBuilder('FLOW.PAGE_N', { n: overlayIndex + 1 })}</div>
                                    <div className="text-black-900 truncate text-sm font-semibold">{pageTitleOnly(overlaySlide, overlayIndex)}</div>
                                </div>
                                <div className="flex shrink-0 items-center gap-3">
                                    {/* Live save state beats the static "changes save automatically" claim. */}
                                    <span aria-live="polite" className={'whitespace-nowrap text-xs ' + (isAutosaveProblem(autosaveStatus.state) ? 'font-medium text-brand-olive' : 'text-black-600')}>
                                        {autosaveStatusLabel(autosaveStatus.state, tBuilder) ?? tBuilder('AUTOSAVE.AUTOMATIC')}
                                    </span>
                                    <button onClick={() => setOverlayId(null)} className="border-app-edge text-black-700 hover:border-app-primary hover:text-app-primary-deep flex items-center gap-1 rounded-md border px-2.5 py-1.5 text-xs font-medium">
                                        <X className="h-3.5 w-3.5" /> {tBuilder('FLOW.BACK_TO_FLOW')}
                                    </button>
                                </div>
                            </div>
                            {/* Same mat + floating-sheet treatment as the main canvas, so
                                "edit a page" looks identical wherever it happens. */}
                            <div ref={overlayMatRef} className="flex min-h-0 flex-1 overflow-auto bg-canvas px-8 py-8" onClick={() => setActiveFieldComponent(null)}>
                                <div className="m-auto shrink-0" style={{ width: SLIDE_W * overlayScale, height: SLIDE_H * overlayScale }}>
                                    <div
                                        className="border-app-edge-strong overflow-hidden rounded border bg-white"
                                        style={{
                                            width: SLIDE_W,
                                            height: SLIDE_H,
                                            transform: `scale(${overlayScale})`,
                                            transformOrigin: 'top left',
                                            // A hairline, not a shadow (DESIGN.md §6).
                                            outline: '1px solid #D0D5DD'
                                        }}
                                    >
                                        <SlideBuilder pageId={overlaySlide.id} />
                                    </div>
                                </div>
                            </div>
                        </div>
                        <div className="border-l-app-edge w-[300px] shrink-0 overflow-y-auto border-l bg-white">
                            <PropertiesDrawer />
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
