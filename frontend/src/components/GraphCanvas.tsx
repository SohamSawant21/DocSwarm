"use client";

import Link from "next/link";
import { useState, useEffect, useMemo, useRef, useCallback } from "react";
import dagre from "dagre";
import {
  ReactFlow,
  Background,
  Handle,
  Position,
  useNodesState,
  useEdgesState,
  getNodesBounds,
  getViewportForBounds,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { toPng, toSvg } from "html-to-image";
import toast from "react-hot-toast";
import Editor from "@monaco-editor/react";
import type { ReactFlowInstance } from "@xyflow/react";
import type {
  UploadResponse,
  CustomNodeData,
  GraphNode,
  GraphEdge,
  GraphOverlayMode,
  NodeRiskLevel,
} from "@/types";
import { useStore } from "@/store/useStore";
import { getIconForFile } from "@/utils/fileIcons";

function getToneCircleClasses(
  tone: CustomNodeData["overlayTone"],
  highlight?: boolean,
  searchMatch?: boolean
): string {
  switch (tone) {
    case "target":
      return "bg-[#eff6ff] border-2 border-[#1d4ed8] shadow-[0_4px_20px_rgba(29,78,216,0.18)] ring-4 ring-[#dbeafe]";
    case "hop1":
      return "bg-[#fffbeb] border-2 border-[#d97706] shadow-sm ring-2 ring-[#fef3c7]";
    case "hop2":
      return "bg-[#fefce8] border-[1.5px] border-[#ca8a04] shadow-sm";
    case "cycle":
      return "bg-[#fef2f2] border-2 border-[#dc2626] shadow-sm ring-2 ring-[#fee2e2]";
    case "vulnerable":
      return "bg-[#ffdad6]/80 border-2 border-[#ba1a1a] shadow-sm ring-2 ring-[#fecaca]";
    case "exposed":
      return "bg-[#fff7ed] border-2 border-[#ea580c] shadow-sm ring-2 ring-[#ffedd5]";
    default:
      if (highlight) {
        return "bg-primary-fixed border-primary shadow-[0_4px_24px_rgba(29,78,216,0.15)] ring-4 ring-primary-fixed-dim ring-opacity-20";
      }
      if (searchMatch) {
        return "bg-secondary-container border-secondary shadow-md ring-2 ring-secondary ring-opacity-40";
      }
      return "bg-surface-container border-outline-variant group-hover:border-primary";
  }
}

function getToneIconClass(
  tone: CustomNodeData["overlayTone"],
  highlight?: boolean,
  searchMatch?: boolean
): string {
  switch (tone) {
    case "target":
      return "text-[#1d4ed8]";
    case "hop1":
      return "text-[#b45309]";
    case "hop2":
      return "text-[#a16207]";
    case "cycle":
      return "text-[#dc2626]";
    case "vulnerable":
      return "text-[#93000a]";
    case "exposed":
      return "text-[#c2410c]";
    default:
      if (highlight) return "text-on-primary-fixed";
      if (searchMatch) return "text-secondary";
      return "text-on-surface";
  }
}

function getToneBadgeClasses(tone: CustomNodeData["overlayTone"]): string {
  switch (tone) {
    case "target":
      return "bg-[#1d4ed8] text-white";
    case "hop1":
      return "bg-[#fef3c7] text-[#92400e] border border-[#f59e0b]/40";
    case "hop2":
      return "bg-[#fef9c3] text-[#854d0e] border border-[#eab308]/40";
    case "cycle":
      return "bg-[#fee2e2] text-[#991b1b] border border-[#ef4444]/40";
    case "vulnerable":
      return "bg-[#ba1a1a] text-white";
    case "exposed":
      return "bg-[#ffedd5] text-[#9a3412] border border-[#fb923c]/50";
    default:
      return "bg-surface-container text-on-surface-variant";
  }
}

function CustomNode({ data }: { data: CustomNodeData }) {
  const computedOpacity =
    data.dimOpacity !== undefined ? data.dimOpacity : data.faded ? 0.3 : 1;
  const isFaded = computedOpacity < 0.5;
  const Icon = getIconForFile(data.label || "").icon;

  return (
    <div style={{ opacity: computedOpacity, transition: "opacity 0.2s" }}>
      <Handle type="target" position={Position.Left} className={isFaded ? "opacity-0" : ""} />

      <div className="flex flex-col items-center gap-1.5 cursor-pointer group">
        <div
          className={`relative w-12 h-12 rounded-full flex items-center justify-center border shadow-sm transition-transform hover:scale-105 ${getToneCircleClasses(
            data.overlayTone,
            data.highlight,
            data.searchMatch
          )}`}
        >
          <Icon
            size={18}
            strokeWidth={1.5}
            className={getToneIconClass(data.overlayTone, data.highlight, data.searchMatch)}
          />
          {data.statusDot && !data.overlayTone && (
            <span
              className={`absolute -top-0.5 -right-0.5 w-2.5 h-2.5 rounded-full border-2 border-surface-bright ${
                data.statusDot === "vulnerable" ? "bg-[#ba1a1a]" : "bg-[#d97706]"
              }`}
              title={
                data.statusDot === "vulnerable"
                  ? "Security finding detected"
                  : "Part of a dependency cycle"
              }
            />
          )}
        </div>
        <span
          className={`font-ui-label text-ui-label ${
            data.highlight
              ? "text-on-surface font-semibold bg-surface-bright px-2 py-0.5 rounded"
              : data.searchMatch
              ? "text-on-surface font-semibold"
              : "text-on-surface-variant group-hover:text-on-surface"
          }`}
        >
          {data.label}
        </span>
        {data.overlayBadge && (
          <span
            className={`px-1.5 py-0.5 rounded text-[0.625rem] font-semibold leading-none tracking-wide ${getToneBadgeClasses(
              data.overlayTone
            )}`}
          >
            {data.overlayBadge}
          </span>
        )}
      </div>
      <Handle type="source" position={Position.Right} className={isFaded ? "opacity-0" : ""} />
    </div>
  );
}

const nodeTypes = {
  customNode: CustomNode,
};

// --- DAGRE LAYOUT ENGINE SETUP ---
const getLayoutedElements = (nodes: GraphNode[], edges: GraphEdge[], direction = "LR") => {
  const dagreGraph = new dagre.graphlib.Graph();
  dagreGraph.setDefaultEdgeLabel(() => ({}));
  dagreGraph.setGraph({ rankdir: direction });

  nodes.forEach((node) => {
    dagreGraph.setNode(node.id, { width: 112.5, height: 60 });
  });

  edges.forEach((edge) => {
    dagreGraph.setEdge(edge.source, edge.target);
  });

  dagre.layout(dagreGraph);

  const newNodes: GraphNode[] = nodes.map((node) => {
    const nodeWithPosition = dagreGraph.node(node.id);
    return {
      ...node,
      targetPosition: Position.Left,
      sourcePosition: Position.Right,
      position: {
        x: nodeWithPosition.x - 56.25,
        y: nodeWithPosition.y - 30,
      },
    };
  });

  return { nodes: newNodes, edges };
};
// ---------------------------------

const MONACO_DETECTED_LANGUAGE_MAP: Record<string, string> = {
  python: "python",
  javascript: "javascript",
  typescript: "typescript",
  tsx: "typescript",
  java: "java",
  c: "c",
  cpp: "cpp",
  go: "go",
  json: "json",
  yaml: "yaml",
  xml: "xml",
  markdown: "markdown",
};

const MONACO_EXTENSION_MAP: Record<string, string> = {
  py: "python",
  js: "javascript",
  jsx: "javascript",
  mjs: "javascript",
  cjs: "javascript",
  ts: "typescript",
  tsx: "typescript",
  java: "java",
  c: "c",
  h: "c",
  cpp: "cpp",
  cc: "cpp",
  cxx: "cpp",
  hpp: "cpp",
  hh: "cpp",
  hxx: "cpp",
  go: "go",
  json: "json",
  yaml: "yaml",
  yml: "yaml",
  xml: "xml",
  md: "markdown",
  toml: "ini",
  sh: "shell",
  css: "css",
  html: "html",
  sql: "sql",
};

const LANGUAGE_DISPLAY_NAMES: Record<string, string> = {
  python: "Python",
  javascript: "JavaScript",
  typescript: "TypeScript",
  tsx: "TypeScript",
  java: "Java",
  c: "C",
  cpp: "C++",
  go: "Go",
  json: "JSON",
  yaml: "YAML",
  xml: "XML",
  toml: "TOML",
  markdown: "Markdown",
  config: "Config",
  text: "Text",
  other: "Other",
};

function getMonacoLanguage(filePath?: string, detectedLanguage?: string): string {
  if (detectedLanguage) {
    const mapped = MONACO_DETECTED_LANGUAGE_MAP[detectedLanguage.toLowerCase()];
    if (mapped) return mapped;
  }
  if (!filePath) return "plaintext";

  const baseName = filePath.split("/").pop()?.toLowerCase() ?? "";
  if (baseName === "dockerfile") return "dockerfile";

  const ext = baseName.includes(".") ? baseName.split(".").pop() ?? "" : "";
  return MONACO_EXTENSION_MAP[ext] ?? "plaintext";
}

function formatLanguageLabel(language?: string): string | null {
  if (!language) return null;
  const key = language.toLowerCase();
  return LANGUAGE_DISPLAY_NAMES[key] ?? language;
}

function getHealthBadgeClasses(grade: string): string {
  switch (grade) {
    case "A":
      return "bg-emerald-50 text-emerald-800 border-emerald-200";
    case "B":
      return "bg-blue-50 text-blue-800 border-blue-200";
    case "C":
      return "bg-amber-50 text-amber-800 border-amber-200";
    default:
      return "bg-red-50 text-red-800 border-red-200";
  }
}

function getRiskPillClasses(risk: NodeRiskLevel): string {
  switch (risk) {
    case "critical":
      return "bg-error-container text-on-error-container border-error/30";
    case "high":
      return "bg-[#ffedd5] text-[#9a3412] border-[#fb923c]/40";
    case "medium":
      return "bg-[#fef3c7] text-[#92400e] border-[#f59e0b]/40";
    default:
      return "bg-emerald-50 text-emerald-800 border-emerald-200";
  }
}

function getSeverityBadgeClasses(severity: string): string {
  switch (severity.toLowerCase()) {
    case "critical":
      return "bg-error-container text-on-error-container";
    case "high":
      return "bg-[#ffedd5] text-[#9a3412]";
    case "medium":
      return "bg-[#fef3c7] text-[#92400e]";
    default:
      return "bg-surface-container text-on-surface-variant";
  }
}

const MAX_RENDER_NODES = 800;

export function GraphCanvas({
  data,
  selectedNodeId,
  onSelectNode,
  activeFileContent,
  isFileLoading,
}: {
  data: UploadResponse;
  selectedNodeId: string | null;
  onSelectNode: (id: string | null) => void;
  activeFileContent?: string | null;
  isFileLoading?: boolean;
}) {
  const [nodes, setNodes, onNodesChange] = useNodesState<GraphNode>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<GraphEdge>([]);
  const [isSourceModalOpen, setIsSourceModalOpen] = useState(false);
  const [reactFlowInstance, setReactFlowInstance] =
    useState<ReactFlowInstance<GraphNode, GraphEdge> | null>(null);
  const [isExporting, setIsExporting] = useState<boolean>(false);

  // Filtering State
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedRole, setSelectedRole] = useState("All");
  const [hideTests, setHideTests] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);

  const containerRef = useRef<HTMLDivElement>(null);

  const {
    intelligence,
    graphOverlayMode,
    activeCycleId,
    blastRadius,
    blastRadiusTarget,
    isBlastRadiusLoading,
    blastRadiusError,
    setGraphOverlayMode,
    setActiveCycleId,
    simulateBlastRadius,
    clearBlastRadius,
  } = useStore();

  const availableRoles = useMemo(() => {
    if (!data?.files) return [];
    const roles = new Set<string>();
    Object.values(data.files).forEach((file) => {
      if (file.role) roles.add(file.role);
    });
    return Array.from(roles).sort();
  }, [data]);

  useEffect(() => {
    const handleFullscreenChange = () => {
      setIsFullscreen(!!document.fullscreenElement);
    };
    document.addEventListener("fullscreenchange", handleFullscreenChange);
    return () => document.removeEventListener("fullscreenchange", handleFullscreenChange);
  }, []);

  const toggleFullscreen = () => {
    if (!document.fullscreenElement) {
      if (containerRef.current) {
        containerRef.current.requestFullscreen().catch((err) => {
          console.error("Error enabling full-screen mode:", err);
          toast.error("Failed to enter full-screen mode.");
        });
      }
    } else if (document.exitFullscreen) {
      void document.exitFullscreen();
    }
  };

  const isTestFile = (filepath: string, role?: string) => {
    if (role && role.toLowerCase().includes("test")) return true;
    const lowerPath = filepath.toLowerCase();
    return (
      lowerPath.includes(".test.") ||
      lowerPath.includes(".spec.") ||
      lowerPath.includes("__tests__") ||
      lowerPath.includes("/test/") ||
      lowerPath.includes("/tests/")
    );
  };

  const handleExport = async (format: "png" | "svg") => {
    if (nodes.length === 0 || !reactFlowInstance) {
      toast.error("Graph is empty, nothing to export.");
      return;
    }
    setIsExporting(true);
    try {
      const nodesBounds = getNodesBounds(nodes);
      const imageWidth = 1920;
      const imageHeight = 1080;

      const targetViewport = getViewportForBounds(
        nodesBounds,
        imageWidth,
        imageHeight,
        0.5,
        2.5,
        0.1
      );

      const viewportEl = document.querySelector(".react-flow__viewport") as HTMLElement;
      if (!viewportEl) {
        throw new Error("Viewport element not found");
      }

      const allSvgs = document.querySelectorAll(".react-flow svg");
      allSvgs.forEach((svg) => {
        if (!svg.getAttribute("xmlns")) {
          svg.setAttribute("xmlns", "http://www.w3.org/2000/svg");
        }
      });

      const directSvgs = Array.from(document.querySelectorAll(".react-flow > svg"));
      const injectedDefs: HTMLElement[] = [];
      directSvgs.forEach((svg) => {
        const clone = svg.cloneNode(true) as HTMLElement;
        clone.style.position = "absolute";
        clone.style.top = "0";
        clone.style.left = "0";
        clone.style.width = "1px";
        clone.style.height = "1px";
        clone.style.opacity = "0";
        clone.style.pointerEvents = "none";
        viewportEl.appendChild(clone);
        injectedDefs.push(clone);
      });

      const edgesSvgs = Array.from(document.querySelectorAll(".react-flow__edges"));
      const originalEdgeStyles: { el: HTMLElement; w: string; h: string; ov: string }[] = [];
      edgesSvgs.forEach((svg) => {
        const el = svg as HTMLElement;
        originalEdgeStyles.push({
          el,
          w: el.style.width,
          h: el.style.height,
          ov: el.style.overflow,
        });
        const exactWidth = imageWidth / targetViewport.zoom;
        const exactHeight = imageHeight / targetViewport.zoom;
        el.style.width = `${Math.max(exactWidth, nodesBounds.width + Math.abs(nodesBounds.x) + 500)}px`;
        el.style.height = `${Math.max(exactHeight, nodesBounds.height + Math.abs(nodesBounds.y) + 500)}px`;
        el.style.overflow = "visible";
      });

      const exportFunc = format === "png" ? toPng : toSvg;

      const dataUrl = await exportFunc(viewportEl, {
        backgroundColor: "#faf8ff",
        width: imageWidth,
        height: imageHeight,
        style: {
          width: `${imageWidth}px`,
          height: `${imageHeight}px`,
          transform: `translate(${targetViewport.x}px, ${targetViewport.y}px) scale(${targetViewport.zoom})`,
        },
      });

      injectedDefs.forEach((def) => def.remove());
      originalEdgeStyles.forEach(({ el, w, h, ov }) => {
        el.style.width = w;
        el.style.height = h;
        el.style.overflow = ov;
      });

      const a = document.createElement("a");
      a.setAttribute("download", `architecture-graph.${format}`);
      a.setAttribute("href", dataUrl);
      a.click();
      toast.success(`Exported as ${format.toUpperCase()}!`);
    } catch (error) {
      console.error("Export error:", error);
      toast.error(`Failed to export ${format.toUpperCase()}`);
    } finally {
      setIsExporting(false);
    }
  };

  const selectedNode =
    selectedNodeId && data.files[selectedNodeId]
      ? { id: selectedNodeId, ...data.files[selectedNodeId] }
      : null;

  const isLargeGraph = (data?.graph?.nodes?.length || 0) > MAX_RENDER_NODES;

  // For graphs <= MAX_RENDER_NODES, Dagre runs only when `data` changes so switching overlays keeps positions stable.
  const standardLayout = useMemo(() => {
    if (!data || !data.graph) return null;
    const rawNodes = data.graph.nodes || [];
    if (rawNodes.length > MAX_RENDER_NODES) return null;
    const rawEdges = data.graph.edges || [];
    return getLayoutedElements(rawNodes, rawEdges, "LR");
  }, [data]);

  // For graphs > MAX_RENDER_NODES, prioritize overlay nodes first before filling remaining slots up to MAX_RENDER_NODES.
  const largeLayout = useMemo(() => {
    if (!data || !data.graph) return null;
    const rawNodes = data.graph.nodes || [];
    if (rawNodes.length <= MAX_RENDER_NODES) return null;
    const rawEdges = data.graph.edges || [];
    const included = new Set<string>();

    // 1. Overlay-priority nodes first
    if (graphOverlayMode === "blast_radius" && blastRadius) {
      included.add(blastRadius.target_file);
      blastRadius.direct_dependents.forEach((d) => included.add(d.file_path));
      blastRadius.transitive_dependents.forEach((d) => included.add(d.file_path));
    } else if (graphOverlayMode === "cycles" && intelligence) {
      if (activeCycleId) {
        const selectedCycle = intelligence.cycles.cycles.find((c) => c.id === activeCycleId);
        selectedCycle?.nodes.forEach((n) => included.add(n));
      } else {
        Object.values(intelligence.node_metrics).forEach((m) => {
          if (m.in_cycle) included.add(m.file_path);
        });
      }
    } else if (graphOverlayMode === "security" && intelligence) {
      Object.values(intelligence.node_metrics).forEach((m) => {
        if (m.is_vulnerable || m.exposed_to_vulnerability) included.add(m.file_path);
      });
    }

    // 2. Selected node and 1-hop neighbors
    if (selectedNodeId) {
      included.add(selectedNodeId);
      rawEdges.forEach((e) => {
        if (e.source === selectedNodeId) included.add(e.target);
        if (e.target === selectedNodeId) included.add(e.source);
      });
    }

    // 3. Search matches
    if (searchQuery) {
      const query = searchQuery.toLowerCase();
      rawNodes.forEach((n) => {
        if (
          n.id.toLowerCase().includes(query) ||
          (n.data.label as string).toLowerCase().includes(query)
        ) {
          included.add(n.id);
        }
      });
    }

    // 4. Fill remaining capacity with highest-degree nodes
    if (included.size < MAX_RENDER_NODES) {
      const degreeMap = new Map<string, number>();
      rawEdges.forEach((e) => {
        degreeMap.set(e.source, (degreeMap.get(e.source) || 0) + 1);
        degreeMap.set(e.target, (degreeMap.get(e.target) || 0) + 1);
      });

      const sortedNodes = [...rawNodes].sort(
        (a, b) => (degreeMap.get(b.id) || 0) - (degreeMap.get(a.id) || 0)
      );

      for (const n of sortedNodes) {
        if (included.size >= MAX_RENDER_NODES) break;
        included.add(n.id);
      }
    }

    const filteredNodes = rawNodes.filter((n) => included.has(n.id));
    const filteredEdges = rawEdges.filter(
      (e) => included.has(e.source) && included.has(e.target)
    );
    return getLayoutedElements(filteredNodes, filteredEdges, "LR");
  }, [
    data,
    selectedNodeId,
    searchQuery,
    graphOverlayMode,
    activeCycleId,
    blastRadius,
    intelligence,
  ]);

  const layoutedNodes = useMemo(
    () => (standardLayout ?? largeLayout)?.nodes ?? [],
    [standardLayout, largeLayout]
  );
  const layoutedEdges = useMemo(
    () => (standardLayout ?? largeLayout)?.edges ?? [],
    [standardLayout, largeLayout]
  );

  // Unified visual styling pass: preserves layout positions while applying search, role, test filters, selection & overlays.
  useEffect(() => {
    if (!data?.files) {
      setNodes(layoutedNodes);
      setEdges(layoutedEdges);
      return;
    }

    const query = searchQuery.toLowerCase();
    const filterMap = new Map<string, { hidden: boolean; faded: boolean; searchMatch: boolean }>();

    Object.keys(data.files).forEach((id) => {
      const fileData = data.files[id];
      const isTest = isTestFile(id, fileData.role);

      let isHidden = false;
      if (hideTests && isTest) isHidden = true;
      if (selectedRole !== "All" && fileData?.role !== selectedRole) isHidden = true;

      let isSearchMatch = false;
      let isFaded = false;

      if (!isHidden && query) {
        if (id.toLowerCase().includes(query) || fileData?.label.toLowerCase().includes(query)) {
          isSearchMatch = true;
        } else {
          isFaded = true;
        }
      }
      filterMap.set(id, { hidden: isHidden, faded: isFaded, searchMatch: isSearchMatch });
    });

    // Build overlay-specific lookup sets
    const blastHopMap = new Map<string, number>();
    const blastEdgeSet = new Set<string>();
    const blastActive = graphOverlayMode === "blast_radius" && blastRadius !== null;
    if (blastActive && blastRadius) {
      blastHopMap.set(blastRadius.target_file, 0);
      blastRadius.direct_dependents.forEach((d) => blastHopMap.set(d.file_path, 1));
      blastRadius.transitive_dependents.forEach((d) =>
        blastHopMap.set(d.file_path, d.hop_distance)
      );
      blastRadius.impacted_edges.forEach((e) => blastEdgeSet.add(`${e.source}=>${e.target}`));
    }

    const cycleNodeSet = new Set<string>();
    const cycleEdgeSet = new Set<string>();
    const cyclesActive =
      graphOverlayMode === "cycles" &&
      intelligence !== null &&
      intelligence.cycles.scc_count > 0;
    if (cyclesActive && intelligence) {
      const selectedCycle = activeCycleId
        ? intelligence.cycles.cycles.find((c) => c.id === activeCycleId)
        : null;
      if (selectedCycle) {
        selectedCycle.nodes.forEach((n) => cycleNodeSet.add(n));
        selectedCycle.edges.forEach((e) => cycleEdgeSet.add(`${e.source}=>${e.target}`));
      } else {
        Object.values(intelligence.node_metrics).forEach((m) => {
          if (m.in_cycle) cycleNodeSet.add(m.file_path);
        });
        intelligence.cycles.cycle_edges.forEach((e) =>
          cycleEdgeSet.add(`${e.source}=>${e.target}`)
        );
      }
    }

    const vulnerableSet = new Set<string>();
    const exposedSet = new Set<string>();
    const securityActive =
      graphOverlayMode === "security" &&
      intelligence !== null &&
      intelligence.vulnerability_propagation.direct_vulnerable_files > 0;
    if (securityActive && intelligence) {
      Object.values(intelligence.node_metrics).forEach((m) => {
        if (m.is_vulnerable) {
          vulnerableSet.add(m.file_path);
        } else if (m.exposed_to_vulnerability) {
          exposedSet.add(m.file_path);
        }
      });
    }

    const nextNodes: GraphNode[] = layoutedNodes.map((n) => {
      const filterState = filterMap.get(n.id) || {
        hidden: false,
        faded: false,
        searchMatch: false,
      };
      const nodeMetrics = intelligence?.node_metrics[n.id];

      let overlayTone: CustomNodeData["overlayTone"] = null;
      let overlayBadge: string | null = null;
      let dimOpacity: number | undefined;
      let statusDot: CustomNodeData["statusDot"] = null;

      if (blastActive) {
        const hop = blastHopMap.get(n.id);
        if (hop === 0) {
          overlayTone = "target";
          overlayBadge = "Target";
          dimOpacity = 1;
        } else if (hop === 1) {
          overlayTone = "hop1";
          overlayBadge = "Hop 1";
          dimOpacity = 1;
        } else if (hop !== undefined && hop >= 2) {
          overlayTone = "hop2";
          overlayBadge = `Hop ${hop}`;
          dimOpacity = 1;
        } else {
          dimOpacity = 0.22;
        }
      } else if (cyclesActive) {
        if (cycleNodeSet.has(n.id)) {
          overlayTone = "cycle";
          overlayBadge = "Cycle";
          dimOpacity = 1;
        } else {
          dimOpacity = 0.22;
        }
      } else if (securityActive) {
        if (vulnerableSet.has(n.id)) {
          overlayTone = "vulnerable";
          overlayBadge = "Vulnerable";
          dimOpacity = 1;
        } else if (exposedSet.has(n.id)) {
          overlayTone = "exposed";
          overlayBadge = "Exposed";
          dimOpacity = 1;
        } else {
          dimOpacity = 0.22;
        }
      } else if (nodeMetrics) {
        if (nodeMetrics.is_vulnerable) {
          statusDot = "vulnerable";
        } else if (nodeMetrics.in_cycle) {
          statusDot = "cycle";
        }
      }

      if (filterState.faded && (dimOpacity === undefined || dimOpacity > 0.3)) {
        dimOpacity = 0.3;
      }

      return {
        ...n,
        hidden: filterState.hidden,
        data: {
          ...n.data,
          highlight: n.id === selectedNodeId,
          faded: filterState.faded,
          searchMatch: filterState.searchMatch,
          overlayTone,
          overlayBadge,
          dimOpacity,
          statusDot,
        },
      };
    });

    const nextEdges: GraphEdge[] = layoutedEdges.map((e) => {
      const sourceState = filterMap.get(e.source);
      const targetState = filterMap.get(e.target);
      const isHidden = !!(sourceState?.hidden || targetState?.hidden);
      const isSearchFaded = !!(sourceState?.faded || targetState?.faded);
      const edgeKey = `${e.source}=>${e.target}`;

      let stroke: string | undefined;
      let strokeWidth: number | undefined;
      let animated = !!e.animated;
      let opacity = isSearchFaded ? 0.15 : 1;

      if (blastActive) {
        if (blastEdgeSet.has(edgeKey)) {
          stroke = e.target === blastRadius?.target_file ? "#1d4ed8" : "#d97706";
          strokeWidth = 2;
          animated = true;
          opacity = isSearchFaded ? 0.3 : 1;
        } else {
          animated = false;
          opacity = 0.1;
        }
      } else if (cyclesActive) {
        if (cycleEdgeSet.has(edgeKey)) {
          stroke = "#dc2626";
          strokeWidth = 2;
          animated = true;
          opacity = isSearchFaded ? 0.3 : 1;
        } else {
          animated = false;
          opacity = 0.1;
        }
      } else if (securityActive) {
        const srcRelevant = vulnerableSet.has(e.source) || exposedSet.has(e.source);
        const tgtRelevant = vulnerableSet.has(e.target) || exposedSet.has(e.target);
        if (srcRelevant && tgtRelevant) {
          stroke = vulnerableSet.has(e.target) ? "#ba1a1a" : "#ea580c";
          strokeWidth = 2;
          animated = true;
          opacity = isSearchFaded ? 0.3 : 1;
        } else {
          animated = false;
          opacity = 0.1;
        }
      }

      return {
        ...e,
        hidden: isHidden,
        animated,
        style: {
          ...e.style,
          stroke,
          strokeWidth,
          opacity,
          transition: "opacity 0.2s",
        },
      };
    });

    setNodes(nextNodes);
    setEdges(nextEdges);
  }, [
    layoutedNodes,
    layoutedEdges,
    searchQuery,
    selectedRole,
    hideTests,
    data,
    selectedNodeId,
    graphOverlayMode,
    activeCycleId,
    blastRadius,
    intelligence,
    setNodes,
    setEdges,
  ]);

  const centerOnNode = useCallback(
    (nodeId: string) => {
      if (!reactFlowInstance) return;
      const node = nodes.find((n) => n.id === nodeId) || layoutedNodes.find((n) => n.id === nodeId);
      if (node?.position) {
        reactFlowInstance.setCenter(node.position.x + 56.25, node.position.y + 30, {
          zoom: 1.2,
          duration: 650,
        });
      }
    },
    [reactFlowInstance, nodes, layoutedNodes]
  );

  // Center node on selection
  useEffect(() => {
    if (selectedNodeId) {
      centerOnNode(selectedNodeId);
    }
  }, [selectedNodeId, centerOnNode]);

  const handleNodeClick = (_: React.MouseEvent, node: GraphNode) => {
    if (graphOverlayMode === "blast_radius" && !blastRadiusTarget && data.session_id) {
      onSelectNode(node.id);
      void simulateBlastRadius(data.session_id, node.id);
      return;
    }
    onSelectNode(node.id === selectedNodeId ? null : node.id);
  };

  const handleModeSelect = (mode: GraphOverlayMode) => {
    if (mode === "blast_radius") {
      if (selectedNodeId && data.session_id) {
        if (selectedNodeId !== blastRadiusTarget || !blastRadius) {
          void simulateBlastRadius(data.session_id, selectedNodeId);
          return;
        }
      }
      setGraphOverlayMode("blast_radius");
      return;
    }
    setGraphOverlayMode(mode);
  };

  const selectedNodeMetrics = selectedNode
    ? intelligence?.node_metrics[selectedNode.id] ?? null
    : null;

  const cycleCount = intelligence?.cycles.scc_count ?? 0;
  const vulnCount = intelligence?.vulnerability_propagation.direct_vulnerable_files ?? 0;

  return (
    <div
      ref={containerRef}
      className={
        isFullscreen
          ? "flex flex-col bg-surface overflow-hidden w-screen h-screen"
          : "flex-1 flex flex-col bg-surface relative overflow-hidden"
      }
    >
      <div className="p-[var(--space-lg)] flex justify-between items-center z-10 relative pointer-events-none">
        <div className="pointer-events-auto">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-h1 text-h1 text-on-surface">System Architecture Map</h1>
            {intelligence && (
              <Link
                href="/insights"
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold border transition-all hover:shadow-sm hover:opacity-90 ${getHealthBadgeClasses(
                  intelligence.health.grade
                )}`}
                title={`Open Architecture Insights\n${intelligence.health.breakdown
                  .map((b) => `${b.category}: ${b.score}/${b.max_score} (${b.reason})`)
                  .join("\n")}`}
              >
                <span className="material-symbols-outlined text-[0.9rem]">monitor_heart</span>
                Health {intelligence.health.score} · {intelligence.health.grade}
              </Link>
            )}
          </div>
          <p className="font-body-md text-body-md text-on-surface-variant mt-1">
            Exploring dependencies for current context.
          </p>
          {isLargeGraph && (
            <div className="mt-2 flex items-center gap-2 bg-secondary-container/50 text-on-secondary-container px-3 py-1.5 rounded text-sm font-medium border border-secondary/20">
              <span className="material-symbols-outlined text-[1rem]">info</span>
              Large repository detected. Rendering contextual neighborhood map (Top {MAX_RENDER_NODES} nodes). Use the File Explorer to explore missing nodes.
            </div>
          )}
        </div>
        <div className="pointer-events-auto flex items-center gap-3">
          <button
            onClick={toggleFullscreen}
            className="flex items-center gap-2 bg-surface-bright border border-outline-variant text-on-surface text-ui-label font-ui-label px-4 py-2 rounded-md transition-colors shadow-sm hover:bg-surface-variant active:scale-95"
            title={isFullscreen ? "Exit Full Screen (Esc)" : "Full Screen"}
          >
            <span className="material-symbols-outlined text-[1rem]">
              {isFullscreen ? "fullscreen_exit" : "fullscreen"}
            </span>
            {isFullscreen ? "Exit Full Screen" : "Full Screen"}
          </button>
          <button
            onClick={() => handleExport("png")}
            disabled={isExporting || nodes.length === 0}
            className={`flex items-center gap-2 bg-surface-bright border border-outline-variant text-on-surface text-ui-label font-ui-label px-4 py-2 rounded-md transition-colors shadow-sm ${
              isExporting || nodes.length === 0
                ? "opacity-50 cursor-not-allowed"
                : "hover:bg-surface-variant active:scale-95"
            }`}
          >
            <span className="material-symbols-outlined text-[1rem]">image</span>
            PNG
          </button>
          <button
            onClick={() => handleExport("svg")}
            disabled={isExporting || nodes.length === 0}
            className={`flex items-center gap-2 bg-surface-bright border border-outline-variant text-on-surface text-ui-label font-ui-label px-4 py-2 rounded-md transition-colors shadow-sm ${
              isExporting || nodes.length === 0
                ? "opacity-50 cursor-not-allowed"
                : "hover:bg-surface-variant active:scale-95"
            }`}
          >
            <span className="material-symbols-outlined text-[1rem]">polyline</span>
            SVG
          </button>
        </div>
      </div>

      <div className="px-[var(--space-lg)] pb-4 flex flex-wrap gap-3 z-10 relative pointer-events-none items-center">
        <div className="pointer-events-auto flex items-center gap-3 bg-surface-bright border border-outline-variant rounded-md px-3 py-1.5 shadow-sm focus-within:border-primary focus-within:ring-1 focus-within:ring-primary transition-all">
          <span className="material-symbols-outlined text-outline">search</span>
          <input
            type="text"
            placeholder="Search files..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="bg-transparent border-none outline-none text-ui-label font-ui-label text-on-surface placeholder:text-on-surface-variant w-44"
          />
          {searchQuery && (
            <button
              onClick={() => setSearchQuery("")}
              className="text-on-surface-variant hover:text-on-surface flex items-center"
            >
              <span className="material-symbols-outlined text-[1rem]">close</span>
            </button>
          )}
        </div>

        <div className="pointer-events-auto flex items-center gap-2 bg-surface-bright border border-outline-variant rounded-md px-3 py-1.5 shadow-sm">
          <span className="material-symbols-outlined text-outline text-[1.125rem]">filter_list</span>
          <select
            value={selectedRole}
            onChange={(e) => setSelectedRole(e.target.value)}
            className="bg-transparent border-none outline-none text-ui-label font-ui-label text-on-surface cursor-pointer pr-2"
          >
            <option value="All">All Roles</option>
            {availableRoles.map((role) => (
              <option key={role} value={role}>
                {role}
              </option>
            ))}
          </select>
        </div>

        <label className="pointer-events-auto flex items-center gap-2 bg-surface-bright border border-outline-variant rounded-md px-3 py-1.5 shadow-sm cursor-pointer hover:bg-surface-variant transition-colors">
          <input
            type="checkbox"
            checked={hideTests}
            onChange={(e) => setHideTests(e.target.checked)}
            className="rounded border-outline text-primary focus:ring-primary h-4 w-4 cursor-pointer"
          />
          <span className="text-ui-label font-ui-label text-on-surface select-none">Hide Tests</span>
        </label>

        {/* Compact Overlay Mode Switcher */}
        <div
          className="pointer-events-auto inline-flex items-center bg-surface-container border border-outline-variant rounded-md p-0.5 shadow-sm"
          role="group"
          aria-label="Graph overlay modes"
        >
          {(
            [
              { id: "standard", label: "Standard" },
              { id: "blast_radius", label: "Blast Radius" },
              { id: "cycles", label: "Cycles", count: cycleCount },
              { id: "security", label: "Security", count: vulnCount },
            ] as { id: GraphOverlayMode; label: string; count?: number }[]
          ).map((tab) => {
            const active = graphOverlayMode === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => handleModeSelect(tab.id)}
                className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-xs font-medium transition-colors ${
                  active
                    ? "bg-surface-bright text-primary shadow-sm"
                    : "text-on-surface-variant hover:text-on-surface"
                }`}
              >
                <span>{tab.label}</span>
                {tab.count !== undefined && tab.count > 0 && (
                  <span
                    className={`px-1.5 py-0.2 rounded-full text-[0.65rem] font-semibold ${
                      tab.id === "security"
                        ? "bg-error-container text-on-error-container"
                        : "bg-[#fef3c7] text-[#92400e]"
                    }`}
                  >
                    {tab.count}
                  </span>
                )}
              </button>
            );
          })}
        </div>

        {graphOverlayMode === "blast_radius" && !blastRadiusTarget && !isBlastRadiusLoading && (
          <span className="pointer-events-auto inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-primary-fixed/70 text-on-primary-fixed border border-primary/20 text-xs font-medium">
            <span className="material-symbols-outlined text-[0.95rem]">touch_app</span>
            Click any file to simulate change impact.
          </span>
        )}

        {(searchQuery || selectedRole !== "All" || hideTests) && (
          <button
            onClick={() => {
              setSearchQuery("");
              setSelectedRole("All");
              setHideTests(false);
            }}
            className="pointer-events-auto text-ui-label font-ui-label text-on-surface-variant hover:text-on-surface hover:underline px-2"
          >
            Clear Filters
          </button>
        )}
      </div>

      <div className="flex-1 relative w-full h-full">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          nodeTypes={nodeTypes}
          fitView
          onlyRenderVisibleElements={true}
          onInit={setReactFlowInstance}
          proOptions={{ hideAttribution: true }}
          onNodeClick={handleNodeClick}
        >
          <Background color="#e2e1ed" gap={16} />
        </ReactFlow>

        {/* Compact Floating Overlay Panel (Bottom-Left) */}
        {graphOverlayMode !== "standard" && (
          <div className="absolute left-6 bottom-6 z-20 w-[23rem] max-w-[calc(100%-3rem)] max-h-[45vh] flex flex-col bg-surface-bright/95 backdrop-blur-sm border border-outline-variant/80 rounded-xl shadow-lg overflow-hidden pointer-events-auto">
            <div className="px-3.5 py-2.5 border-b border-surface-variant bg-surface flex items-center justify-between shrink-0">
              <div className="flex items-center gap-2 min-w-0">
                <span className="material-symbols-outlined text-[1.05rem] text-primary">
                  {graphOverlayMode === "blast_radius"
                    ? "radar"
                    : graphOverlayMode === "cycles"
                    ? "cycle"
                    : "shield"}
                </span>
                <span className="font-ui-label text-xs font-semibold text-on-surface truncate">
                  {graphOverlayMode === "blast_radius"
                    ? "Blast Radius Simulation"
                    : graphOverlayMode === "cycles"
                    ? "Circular Dependencies"
                    : "Security Exposure"}
                </span>
              </div>
              <button
                type="button"
                onClick={
                  graphOverlayMode === "blast_radius"
                    ? clearBlastRadius
                    : () => setGraphOverlayMode("standard")
                }
                className="text-on-surface-variant hover:text-on-surface flex items-center p-0.5 rounded"
                title="Exit overlay mode"
              >
                <span className="material-symbols-outlined text-[1rem]">close</span>
              </button>
            </div>

            <div className="p-3.5 overflow-y-auto space-y-3 text-xs">
              {graphOverlayMode === "blast_radius" && (
                <>
                  {isBlastRadiusLoading ? (
                    <div className="flex items-center gap-2 text-on-surface-variant py-2">
                      <span className="material-symbols-outlined animate-spin text-primary text-[1rem]">
                        progress_activity
                      </span>
                      <span>Computing upstream blast radius...</span>
                    </div>
                  ) : blastRadiusError ? (
                    <div className="p-2.5 rounded-lg bg-error-container/70 text-on-error-container border border-error/20">
                      {blastRadiusError}
                    </div>
                  ) : !blastRadius ? (
                    <p className="text-on-surface-variant">
                      Select any node on the canvas or click{" "}
                      <span className="font-semibold text-on-surface">Simulate Impact</span> in the
                      inspector to trace upstream dependents.
                    </p>
                  ) : (
                    <>
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="font-code font-semibold text-on-surface truncate" title={blastRadius.target_file}>
                            {blastRadius.target_file}
                          </div>
                          <div className="text-on-surface-variant text-[0.7rem]">
                            {blastRadius.target_role}
                          </div>
                        </div>
                        <span className="shrink-0 px-2 py-0.5 rounded-full bg-primary-fixed text-on-primary-fixed font-semibold">
                          {blastRadius.total_impacted_count} files ({blastRadius.impact_percentage}%)
                        </span>
                      </div>

                      <div className="grid grid-cols-2 gap-2">
                        <div className="p-2 rounded-lg bg-[#fffbeb] border border-[#f59e0b]/30">
                          <div className="text-[0.65rem] uppercase tracking-wider text-[#92400e]">
                            Direct (Hop 1)
                          </div>
                          <div className="text-sm font-semibold text-[#78350f]">
                            {blastRadius.direct_dependents_count}
                          </div>
                        </div>
                        <div className="p-2 rounded-lg bg-[#fefce8] border border-[#eab308]/30">
                          <div className="text-[0.65rem] uppercase tracking-wider text-[#854d0e]">
                            Transitive (Hop 2+)
                          </div>
                          <div className="text-sm font-semibold text-[#713f12]">
                            {blastRadius.transitive_dependents_count}
                          </div>
                        </div>
                      </div>

                      {(blastRadius.impacted_entry_points.length > 0 ||
                        blastRadius.impacted_routes.length > 0) && (
                        <div className="flex flex-wrap gap-1.5">
                          {blastRadius.impacted_entry_points.length > 0 && (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-error-container/70 text-on-error-container font-medium">
                              <span className="material-symbols-outlined text-[0.8rem]">warning</span>
                              {blastRadius.impacted_entry_points.length} Entry Point(s)
                            </span>
                          )}
                          {blastRadius.impacted_routes.length > 0 && (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-[#ffedd5] text-[#9a3412] font-medium">
                              <span className="material-symbols-outlined text-[0.8rem]">alt_route</span>
                              {blastRadius.impacted_routes.length} Route(s)
                            </span>
                          )}
                        </div>
                      )}

                      {blastRadius.total_impacted_count === 0 ? (
                        <div className="p-2 rounded bg-surface-container text-on-surface-variant">
                          No upstream files depend on this file.
                        </div>
                      ) : (
                        <div className="space-y-1">
                          {[...blastRadius.direct_dependents, ...blastRadius.transitive_dependents].map(
                            (dep) => (
                              <div
                                key={dep.file_path}
                                className="flex items-center justify-between gap-2 px-2 py-1.5 rounded-md hover:bg-surface-container transition-colors"
                              >
                                <button
                                  type="button"
                                  onClick={() => onSelectNode(dep.file_path)}
                                  className="flex items-center gap-2 min-w-0 flex-1 text-left"
                                >
                                  <span
                                    className={`shrink-0 px-1.5 py-0.5 rounded text-[0.625rem] font-semibold ${
                                      dep.hop_distance === 1
                                        ? "bg-[#fef3c7] text-[#92400e]"
                                        : "bg-[#fef9c3] text-[#854d0e]"
                                    }`}
                                  >
                                    Hop {dep.hop_distance}
                                  </span>
                                  <span className="font-code text-on-surface truncate" title={dep.file_path}>
                                    {dep.file_path}
                                  </span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() => {
                                    if (data.session_id) {
                                      void simulateBlastRadius(data.session_id, dep.file_path);
                                    }
                                  }}
                                  className="shrink-0 p-1 rounded text-on-surface-variant hover:text-primary hover:bg-surface-bright"
                                  title={`Simulate blast radius from ${dep.file_path}`}
                                >
                                  <span className="material-symbols-outlined text-[0.95rem]">
                                    radar
                                  </span>
                                </button>
                              </div>
                            )
                          )}
                        </div>
                      )}
                    </>
                  )}
                </>
              )}

              {graphOverlayMode === "cycles" && (
                <>
                  {!intelligence ? (
                    <p className="text-on-surface-variant">Loading cycle analysis...</p>
                  ) : intelligence.cycles.scc_count === 0 ? (
                    <div className="flex items-center gap-2 p-2.5 rounded-lg bg-emerald-50 text-emerald-800 border border-emerald-200">
                      <span className="material-symbols-outlined text-[1rem]">check_circle</span>
                      <span>No circular dependencies detected</span>
                    </div>
                  ) : (
                    <>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-on-surface-variant">
                          <strong className="text-on-surface">{intelligence.cycles.scc_count}</strong>{" "}
                          SCC(s) ·{" "}
                          <strong className="text-on-surface">
                            {intelligence.cycles.total_cyclic_nodes}
                          </strong>{" "}
                          cyclic file(s)
                        </span>
                        <button
                          type="button"
                          onClick={() => setActiveCycleId(null)}
                          className={`px-2 py-0.5 rounded-full text-[0.7rem] font-medium border transition-colors ${
                            activeCycleId === null
                              ? "bg-[#fee2e2] text-[#991b1b] border-[#ef4444]/40"
                              : "bg-surface text-on-surface-variant border-outline-variant hover:text-on-surface"
                          }`}
                        >
                          All Cycles
                        </button>
                      </div>

                      <div className="space-y-1.5">
                        {intelligence.cycles.cycles.map((cycle, idx) => {
                          const isSelected = activeCycleId === cycle.id;
                          return (
                            <button
                              key={cycle.id}
                              type="button"
                              onClick={() => {
                                setActiveCycleId(isSelected ? null : cycle.id);
                                if (cycle.nodes.length > 0) {
                                  centerOnNode(cycle.nodes[0]);
                                }
                              }}
                              className={`w-full text-left p-2 rounded-lg border transition-colors ${
                                isSelected
                                  ? "bg-[#fef2f2] border-[#dc2626]/50"
                                  : "bg-surface border-surface-variant hover:bg-surface-container"
                              }`}
                            >
                              <div className="flex items-center justify-between mb-1">
                                <span className="font-semibold text-on-surface">
                                  Cycle {idx + 1}
                                </span>
                                <span className="text-[0.68rem] text-[#991b1b] font-medium">
                                  {cycle.length} files
                                </span>
                              </div>
                              <div className="font-code text-[0.7rem] text-on-surface-variant break-all">
                                {[...cycle.nodes, cycle.nodes[0]].join(" → ")}
                              </div>
                            </button>
                          );
                        })}
                      </div>
                    </>
                  )}
                </>
              )}

              {graphOverlayMode === "security" && (
                <>
                  {!intelligence ? (
                    <p className="text-on-surface-variant">Loading security propagation...</p>
                  ) : intelligence.vulnerability_propagation.direct_vulnerable_files === 0 ? (
                    <div className="flex items-center gap-2 p-2.5 rounded-lg bg-emerald-50 text-emerald-800 border border-emerald-200">
                      <span className="material-symbols-outlined text-[1rem]">verified_user</span>
                      <span>No security vulnerabilities detected in audit</span>
                    </div>
                  ) : (
                    <>
                      <div className="grid grid-cols-3 gap-1.5 text-center">
                        <div className="p-1.5 rounded-lg bg-[#ffdad6]/60 border border-[#ba1a1a]/20">
                          <div className="text-[0.6rem] uppercase text-[#93000a]">Vulnerable</div>
                          <div className="font-semibold text-sm text-[#93000a]">
                            {intelligence.vulnerability_propagation.direct_vulnerable_files}
                          </div>
                        </div>
                        <div className="p-1.5 rounded-lg bg-[#fff7ed] border border-[#ea580c]/30">
                          <div className="text-[0.6rem] uppercase text-[#9a3412]">Exposed</div>
                          <div className="font-semibold text-sm text-[#9a3412]">
                            {intelligence.vulnerability_propagation.transitively_exposed_files}
                          </div>
                        </div>
                        <div className="p-1.5 rounded-lg bg-surface-container border border-outline-variant">
                          <div className="text-[0.6rem] uppercase text-on-surface-variant">
                            Entry Pts
                          </div>
                          <div className="font-semibold text-sm text-on-surface">
                            {intelligence.vulnerability_propagation.exposed_entry_points}
                          </div>
                        </div>
                      </div>

                      <div className="space-y-2">
                        {intelligence.vulnerability_propagation.chains.map((chain) => (
                          <div
                            key={chain.vulnerable_file}
                            className="p-2 rounded-lg bg-surface border border-surface-variant space-y-1.5"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <button
                                type="button"
                                onClick={() => onSelectNode(chain.vulnerable_file)}
                                className="font-code font-semibold text-on-surface hover:text-primary truncate text-left"
                                title={chain.vulnerable_file}
                              >
                                {chain.vulnerable_file}
                              </button>
                              <span
                                className={`shrink-0 px-1.5 py-0.5 rounded text-[0.625rem] font-semibold ${getSeverityBadgeClasses(
                                  chain.highest_severity
                                )}`}
                              >
                                {chain.highest_severity}
                              </span>
                            </div>
                            {chain.sample_chains.slice(0, 2).map((pathList, i) => (
                              <button
                                key={`${chain.vulnerable_file}-chain-${i}`}
                                type="button"
                                onClick={() => onSelectNode(pathList[0])}
                                className="block w-full text-left font-code text-[0.68rem] text-on-surface-variant hover:text-on-surface break-all"
                              >
                                {pathList.join(" → ")}
                              </button>
                            ))}
                          </div>
                        ))}
                      </div>
                    </>
                  )}
                </>
              )}
            </div>
          </div>
        )}

        {/* Integrated Sidebar Panel for Metadata (overlaying graph) */}
        {selectedNode && (
          <div className="absolute right-6 top-6 bottom-6 w-80 bg-surface-bright border border-surface-variant rounded-xl shadow-[0_8px_32px_rgba(0,0,0,0.03)] flex flex-col overflow-hidden z-30 pointer-events-auto max-h-[calc(100%-48px)]">
            <div className="p-4 border-b border-surface-variant flex justify-between items-center bg-surface shrink-0">
              <div className="flex items-center gap-2 min-w-0">
                {(() => {
                  const Icon = getIconForFile(selectedNode.label || "").icon;
                  return <Icon size={15} strokeWidth={1.75} className="text-primary shrink-0" />;
                })()}
                <div className="min-w-0">
                  <h3 className="font-ui-label text-ui-label text-on-surface truncate">
                    {selectedNode.label}
                  </h3>
                  {(selectedNode.role || selectedNode.language) && (
                    <div className="flex items-center gap-1.5 text-[0.65rem] text-on-surface-variant mt-0.5 truncate">
                      {selectedNode.role && <span className="truncate">{selectedNode.role}</span>}
                      {selectedNode.role && selectedNode.language && <span>&middot;</span>}
                      {selectedNode.language && (
                        <span className="px-1.5 py-0.2 rounded bg-surface-container border border-outline-variant/60 text-on-surface font-medium shrink-0">
                          {formatLanguageLabel(selectedNode.language)}
                        </span>
                      )}
                    </div>
                  )}
                </div>
              </div>
              <button
                className="text-on-surface-variant hover:text-on-surface"
                onClick={() => onSelectNode(null)}
              >
                <span className="material-symbols-outlined text-[1.1250rem]">close</span>
              </button>
            </div>
            <div className="p-4 flex-1 overflow-y-auto">
              {selectedNodeMetrics && (
                <div className="mb-4 grid grid-cols-4 gap-1.5 p-2.5 rounded-lg bg-surface border border-surface-variant text-center">
                  <div>
                    <div className="text-[0.6rem] uppercase tracking-wider text-outline">Fan-In</div>
                    <div className="text-xs font-semibold text-on-surface mt-0.5">
                      {selectedNodeMetrics.fan_in}
                    </div>
                  </div>
                  <div>
                    <div className="text-[0.6rem] uppercase tracking-wider text-outline">Fan-Out</div>
                    <div className="text-xs font-semibold text-on-surface mt-0.5">
                      {selectedNodeMetrics.fan_out}
                    </div>
                  </div>
                  <div>
                    <div className="text-[0.6rem] uppercase tracking-wider text-outline">
                      Instability
                    </div>
                    <div className="text-xs font-semibold text-on-surface mt-0.5">
                      {selectedNodeMetrics.instability.toFixed(2)}
                    </div>
                  </div>
                  <div>
                    <div className="text-[0.6rem] uppercase tracking-wider text-outline">Risk</div>
                    <div className="mt-0.5">
                      <span
                        className={`inline-block px-1.5 py-0.5 rounded text-[0.6rem] font-semibold capitalize border ${getRiskPillClasses(
                          selectedNodeMetrics.risk_level
                        )}`}
                      >
                        {selectedNodeMetrics.risk_level}
                      </span>
                    </div>
                  </div>
                </div>
              )}

              <div className="mb-6">
                {isFileLoading ? (
                  <div className="flex flex-col items-center justify-center p-4 bg-surface rounded border border-surface-variant">
                    <span className="material-symbols-outlined animate-spin text-primary mb-2">
                      progress_activity
                    </span>
                    <span className="text-xs text-on-surface-variant">Loading content...</span>
                  </div>
                ) : activeFileContent ? (
                  <pre className="text-xs overflow-x-auto text-outline font-code bg-surface p-2 rounded border border-surface-variant">
                    {activeFileContent.substring(0, 500)}
                    {activeFileContent.length > 500 && "..."}
                  </pre>
                ) : (
                  <p className="font-body-md text-body-md text-on-surface-variant">
                    No content available.
                  </p>
                )}
              </div>
              <div className="space-y-4">
                <div>
                  <span className="font-ui-label text-ui-label text-outline uppercase tracking-wider text-[0.6250rem] block mb-1">
                    Dependencies
                  </span>
                  <div className="flex flex-wrap gap-2">
                    {selectedNode.imports?.length > 0 ? (
                      selectedNode.imports.map((imp: string, i: number) => (
                        <span
                          key={i}
                          className="bg-surface-container px-2 py-1 rounded text-xs font-code text-on-surface-variant truncate max-w-full"
                        >
                          {imp}
                        </span>
                      ))
                    ) : (
                      <span className="text-xs text-on-surface-variant">None detected</span>
                    )}
                  </div>
                </div>
              </div>
            </div>
            <div className="p-4 border-t border-surface-variant bg-surface shrink-0 flex gap-2">
              <button
                type="button"
                className="flex-1 py-2 px-2 bg-surface-container text-on-surface font-ui-label text-ui-label rounded-md border border-outline-variant hover:bg-surface-variant transition-colors"
                onClick={() => {
                  if (data.session_id) {
                    void simulateBlastRadius(data.session_id, selectedNode.id);
                  }
                }}
              >
                Simulate Impact
              </button>
              <button
                type="button"
                className="flex-1 py-2 px-2 bg-primary text-on-primary font-ui-label text-ui-label rounded-md hover:bg-on-primary-fixed-variant transition-colors"
                onClick={() => setIsSourceModalOpen(true)}
              >
                View Source
              </button>
            </div>
          </div>
        )}

        {/* Source Code Modal Overlay */}
        {isSourceModalOpen && selectedNode && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-8">
            <div className="bg-surface-bright border border-surface-variant rounded-xl shadow-2xl flex flex-col w-full max-w-5xl h-full max-h-[85vh] overflow-hidden">
              <div className="p-4 border-b border-surface-variant flex justify-between items-center bg-surface shrink-0">
                <div className="flex items-center gap-2">
                  <span className="material-symbols-outlined text-primary text-[1.2500rem]">
                    code
                  </span>
                  <h3 className="font-ui-label text-ui-label text-on-surface truncate">
                    {selectedNode.id}
                  </h3>
                </div>
                <button
                  className="text-on-surface-variant hover:text-on-surface"
                  onClick={() => setIsSourceModalOpen(false)}
                >
                  <span className="material-symbols-outlined text-[1.5000rem]">close</span>
                </button>
              </div>
              <div className="flex-1 bg-[#1e1e1e] overflow-hidden">
                <Editor
                  height="100%"
                  language={getMonacoLanguage(selectedNode.id, selectedNode.language)}
                  theme="vs-dark"
                  value={isFileLoading ? "// Loading..." : activeFileContent || ""}
                  options={{
                    readOnly: true,
                    minimap: { enabled: true },
                    scrollBeyondLastLine: false,
                    wordWrap: "on",
                    fontSize: 11,
                  }}
                />
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
