"use client";

import { useMemo, useState } from "react";
import {
  Background,
  Controls,
  Handle,
  MiniMap,
  Position,
  ReactFlow,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { GitBranch, X } from "lucide-react";
import type { GraphNodeData, GraphPayload } from "@/lib/api";

type FileFlowNode = Node<GraphNodeData, "fileNode">;

function FileNodeCard({ data, selected }: NodeProps<FileFlowNode>) {
  const border = data.inCycle ? "border-rose-400" : data.isTest ? "border-sky-400" : "border-slate-600";
  const stats = [
    ["LOC", data.loc],
    ["Avg", data.avgComplexity.toFixed(1)],
    ["In", data.fanIn],
    ["Fn", data.functionCount],
    ["Max", data.maxComplexity.toFixed(1)],
    ["Out", data.fanOut],
  ];

  // The API's grid has a 140px row pitch. Keep the full path and extra details in the drawer.
  return (
    <div
      className={`w-[224px] rounded-xl border bg-[#0c1822] p-3 shadow-lg ${border} ${selected ? "ring-2 ring-cyan-300" : ""}`}
    >
      <Handle type="target" position={Position.Top} className="!bg-slate-400" />
      <div className="flex items-center gap-1.5">
        <GitBranch size={14} className="shrink-0 text-cyan-300" />
        <span className="truncate text-sm font-semibold text-slate-100" title={data.path}>
          {data.label}
        </span>
        {data.isTest && <span className="text-xs text-sky-300">test</span>}
        {data.inCycle && <span className="text-xs text-rose-300">cycle</span>}
      </div>
      <p className="truncate text-[11px] leading-4 text-slate-400" title={data.path}>
        {data.path}
      </p>
      <div className="mt-2 grid grid-cols-3 gap-x-2 border-t border-line pt-1.5 text-[11px] leading-4">
        {stats.map(([label, value]) => (
          <span key={label} className="whitespace-nowrap text-slate-400">
            {label} <b className="font-mono text-slate-200">{value}</b>
          </span>
        ))}
      </div>
      <Handle type="source" position={Position.Bottom} className="!bg-slate-400" />
    </div>
  );
}

const fitOptions = { padding: 0.22, minZoom: 0.02, maxZoom: 1.5 };
const nodeTypes = { fileNode: FileNodeCard };

export default function DependencyGraph({ graph }: { graph: GraphPayload }) {
  const [selected, setSelected] = useState<FileFlowNode | null>(null);
  const nodes = graph.nodes;
  const edges = useMemo(
    () =>
      graph.edges.map((edge) => ({
        ...edge,
        style: edge.data.isCircular ? { stroke: "#fb7185", strokeWidth: 2 } : { stroke: "#456170" },
        label: edge.data.isCircular ? "cycle" : undefined,
        labelStyle: { fill: "#fda4af", fontSize: 9 },
        labelBgStyle: { fill: "#0c1822", fillOpacity: 0.9 },
      })),
    [graph.edges],
  );

  if (nodes.length === 0)
    return (
      <div className="flex min-h-[360px] items-center justify-center rounded-xl border border-dashed border-line bg-ink/30 text-center">
        <div>
          <GitBranch size={22} className="mx-auto text-slate-400" />
          <p className="mt-3 text-sm text-slate-400">No files were returned for the dependency graph.</p>
        </div>
      </div>
    );

  return (
    <div className="xy-flow-shell relative h-[460px] sm:h-[620px] overflow-hidden rounded-xl border border-line bg-[#08121a]">
      <ReactFlow<FileFlowNode>
        defaultNodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        nodesConnectable={false}
        deleteKeyCode={null}
        fitView
        fitViewOptions={fitOptions}
        onNodeClick={(_, node) => setSelected(node)}
        onPaneClick={() => setSelected(null)}
        minZoom={fitOptions.minZoom}
        maxZoom={2}
        attributionPosition="bottom-right"
      >
        <Background color="#20323d" gap={24} size={1} />
        <Controls showInteractive={false} fitViewOptions={fitOptions} />
        <MiniMap
          className="!mb-7"
          pannable
          zoomable
          nodeColor={(node) => (node.data?.inCycle ? "#fb7185" : node.data?.isTest ? "#60a5fa" : "#5eead4")}
          maskColor="rgba(7, 16, 24, 0.75)"
        />
      </ReactFlow>
      <div className="pointer-events-none absolute left-4 top-4 rounded-lg border border-line bg-panel/90 px-3 py-2 text-[11px] text-slate-400">
        {nodes.length} files · {edges.length === 0 ? "No imports found" : `${edges.length} imports`}{" "}
        <span className={graph.cycles.length ? "ml-2 text-rose-300" : "ml-2"}>
          {graph.cycles.length} {graph.cycles.length === 1 ? "cycle" : "cycles"}
        </span>
      </div>
      {selected && (
        <aside className="absolute right-4 top-4 z-10 max-h-[calc(100%-2rem)] w-[min(290px,calc(100%-2rem))] overflow-y-auto rounded-xl border border-line bg-[#0d1822]/95 p-4 shadow-2xl backdrop-blur">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-xs uppercase tracking-[0.16em] text-cyan-300">File detail</p>
              <h3 className="mt-1 break-all text-sm font-semibold text-white">{selected.data.label}</h3>
            </div>
            <button
              onClick={() => setSelected(null)}
              className="rounded-md p-1 text-slate-400 hover:bg-white/5 hover:text-white"
              aria-label="Close file detail"
            >
              <X size={15} />
            </button>
          </div>
          <p className="mt-3 break-all font-mono text-[11px] leading-5 text-slate-400">
            {selected.data.path}
          </p>
          <div className="mt-4 grid grid-cols-2 gap-2">
            {[
              ["Language", selected.data.language || "unknown"],
              ["LOC", selected.data.loc],
              ["Functions", selected.data.functionCount],
              ["Avg complexity", selected.data.avgComplexity.toFixed(1)],
              ["Max complexity", selected.data.maxComplexity.toFixed(1)],
              ["Fan-in / out", `${selected.data.fanIn} / ${selected.data.fanOut}`],
            ].map(([label, value]) => (
              <div key={label} className="rounded-lg border border-line bg-ink/60 p-2.5">
                <p className="text-[10px] text-slate-400">{label}</p>
                <p className="mt-1 truncate text-xs text-slate-200">{value}</p>
              </div>
            ))}
          </div>
          <div className="mt-4 flex gap-2 text-[11px]">
            {selected.data.isTest && (
              <span className="rounded-full bg-sky-400/10 px-2 py-1 text-sky-300">Test file</span>
            )}
            {selected.data.inCycle && (
              <span className="rounded-full bg-rose-400/10 px-2 py-1 text-rose-300">
                Circular dependency
              </span>
            )}
            {!selected.data.isTest && !selected.data.inCycle && (
              <span className="rounded-full bg-slate-800 px-2 py-1 text-slate-400">Source file</span>
            )}
          </div>
        </aside>
      )}
    </div>
  );
}
