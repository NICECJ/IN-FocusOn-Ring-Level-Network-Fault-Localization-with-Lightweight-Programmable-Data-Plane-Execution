from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Dict, Iterable, List, Sequence, Tuple

Node = str
Link = Tuple[Node, Node]
Path = Tuple[Node, ...]


def canonical_link(a: Node, b: Node) -> Link:
    return tuple(sorted((a, b)))  # type: ignore[return-value]


@dataclass(frozen=True)
class Graph:
    """Small undirected graph helper for topology-level experiments."""

    adjacency: Dict[Node, Tuple[Node, ...]]

    @classmethod
    def from_edges(cls, edges: Iterable[Link]) -> "Graph":
        adj: Dict[Node, set[Node]] = {}
        for a, b in edges:
            adj.setdefault(a, set()).add(b)
            adj.setdefault(b, set()).add(a)
        return cls({node: tuple(sorted(neigh)) for node, neigh in adj.items()})

    @property
    def nodes(self) -> Tuple[Node, ...]:
        return tuple(sorted(self.adjacency))

    @property
    def links(self) -> Tuple[Link, ...]:
        seen = set()
        links: List[Link] = []
        for a, neigh in self.adjacency.items():
            for b in neigh:
                link = canonical_link(a, b)
                if link not in seen:
                    seen.add(link)
                    links.append(link)
        return tuple(sorted(links))

    def shortest_path(self, src: Node, dst: Node, failed: Link | None = None) -> Path:
        if src == dst:
            return (src,)
        failed = canonical_link(*failed) if failed else None
        q: deque[Path] = deque([(src,)])
        seen = {src}
        while q:
            path = q.popleft()
            for nxt in self.adjacency[path[-1]]:
                if failed and canonical_link(path[-1], nxt) == failed:
                    continue
                if nxt in seen:
                    continue
                new_path = path + (nxt,)
                if nxt == dst:
                    return new_path
                seen.add(nxt)
                q.append(new_path)
        return ()

    def all_shortest_paths(self, failed: Link | None = None) -> Dict[Tuple[Node, Node], Path]:
        paths: Dict[Tuple[Node, Node], Path] = {}
        for src in self.nodes:
            for dst in self.nodes:
                if src != dst:
                    paths[(src, dst)] = self.shortest_path(src, dst, failed=failed)
        return paths


def path_contains_link(path: Sequence[Node], link: Link) -> bool:
    target = canonical_link(*link)
    return any(canonical_link(path[i], path[i + 1]) == target for i in range(len(path) - 1))


def path_contains_pattern(path: Sequence[Node], pattern: Sequence[Node]) -> bool:
    if not pattern:
        return False
    if len(pattern) == 1:
        return pattern[0] in path
    width = len(pattern)
    return any(tuple(path[i : i + width]) == tuple(pattern) for i in range(len(path) - width + 1))
