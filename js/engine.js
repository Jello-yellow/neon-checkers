/* Neon Checkers - board rules, power-ups and the 4-tier AI.
   This is a direct port of the Python engine so the two versions play the same. */

"use strict";

function inBounds(r, c) {
  return r >= 0 && r < BOARD_SIZE && c >= 0 && c < BOARD_SIZE;
}

function newPiece(color) {
  return { color, king: false, shield: false };
}

function createBoard() {
  const board = [];
  for (let r = 0; r < BOARD_SIZE; r += 1) {
    const row = [];
    for (let c = 0; c < BOARD_SIZE; c += 1) {
      if ((r + c) % 2 === 1) {
        if (r < 3) row.push(newPiece("BLUE"));
        else if (r > 4) row.push(newPiece("RED"));
        else row.push(null);
      } else {
        row.push(null);
      }
    }
    board.push(row);
  }
  return board;
}

function cloneBoard(board) {
  return board.map((row) => row.map((piece) => (piece ? { ...piece } : null)));
}

function cloneTiles(tiles) {
  return new Map(tiles);
}

/* ---------- power-up tiles ---------- */

function spawnPowerups(state, count) {
  const emptyDark = [];
  for (let r = 0; r < BOARD_SIZE; r += 1) {
    for (let c = 0; c < BOARD_SIZE; c += 1) {
      const key = tileKey(r, c);
      if ((r + c) % 2 === 1 && !state.board[r][c] && !state.tiles.has(key)) {
        emptyDark.push([r, c]);
      }
    }
  }
  // Fisher-Yates, same effect as the Python random.shuffle.
  for (let i = emptyDark.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [emptyDark[i], emptyDark[j]] = [emptyDark[j], emptyDark[i]];
  }
  const keys = Object.keys(POWERUPS);
  for (const [r, c] of emptyDark.slice(0, count)) {
    state.tiles.set(tileKey(r, c), keys[Math.floor(Math.random() * keys.length)]);
  }
}

/* ---------- move generation ---------- */

function getValidMovesForBoard(board, r, c, jumpsOnly = false) {
  const moves = new Map();
  const piece = board[r][c];
  if (!piece) return moves;

  let dirs;
  if (piece.king) {
    dirs = [[-1, -1], [-1, 1], [1, -1], [1, 1]];
  } else {
    dirs = piece.color === "RED" ? [[-1, -1], [-1, 1]] : [[1, -1], [1, 1]];
  }

  for (const [dr, dc] of dirs) {
    const mr = r + dr;
    const mc = c + dc;
    const jr = r + 2 * dr;
    const jc = c + 2 * dc;
    if (inBounds(jr, jc)) {
      const mid = board[mr][mc];
      if (mid && mid.color !== piece.color && board[jr][jc] === null) {
        moves.set(tileKey(jr, jc), [mr, mc]);
      }
    }
  }

  if (jumpsOnly) return moves;

  for (const [dr, dc] of dirs) {
    const nr = r + dr;
    const nc = c + dc;
    if (inBounds(nr, nc) && board[nr][nc] === null) {
      moves.set(tileKey(nr, nc), null);
    }
  }
  return moves;
}

function getValidMoves(state, r, c, jumpsOnly = false) {
  return getValidMovesForBoard(state.board, r, c, jumpsOnly);
}

function getAllMovesForColor(board, color, chainPiece = null) {
  if (chainPiece) {
    const [r, c] = chainPiece;
    const jumps = getValidMovesForBoard(board, r, c, true);
    const out = [];
    for (const [dest, cap] of jumps) out.push([[r, c], parseTileKey(dest), cap]);
    return out;
  }
  const out = [];
  for (let r = 0; r < BOARD_SIZE; r += 1) {
    for (let c = 0; c < BOARD_SIZE; c += 1) {
      const piece = board[r][c];
      if (!piece || piece.color !== color) continue;
      for (const [dest, cap] of getValidMovesForBoard(board, r, c)) {
        out.push([[r, c], parseTileKey(dest), cap]);
      }
    }
  }
  return out;
}

/* ---------- one simulated step (used by the search) ---------- */

function simulateStep(board, tiles, start, end, cap, color) {
  const b = cloneBoard(board);
  const t = cloneTiles(tiles);
  const [sr, sc] = start;
  let [er, ec] = end;
  const piece = b[sr][sc];
  b[sr][sc] = null;
  b[er][ec] = piece;

  let wasCapture = false;
  let shieldBlocked = false;
  let teleported = false;

  if (cap) {
    const [cr, cc] = cap;
    const target = b[cr][cc];
    if (target && target.shield) {
      target.shield = false;
      b[er][ec] = null;
      b[sr][sc] = piece;
      er = sr;
      ec = sc;
      shieldBlocked = true;
    } else {
      b[cr][cc] = null;
      wasCapture = true;
    }
  }

  if ((piece.color === "RED" && er === 0) || (piece.color === "BLUE" && er === BOARD_SIZE - 1)) {
    piece.king = true;
  }

  let extraTurn = false;
  const landedKey = tileKey(er, ec);
  if (t.has(landedKey)) {
    const ptype = t.get(landedKey);
    t.delete(landedKey);
    if (ptype === "BOOST") {
      extraTurn = true;
    } else if (ptype === "SHIELD") {
      piece.shield = true;
    } else if (ptype === "PORTAL") {
      teleported = true;
    } else if (ptype === "BOMB") {
      for (let dr = -1; dr <= 1; dr += 1) {
        for (let dc = -1; dc <= 1; dc += 1) {
          const br = er + dr;
          const bc = ec + dc;
          if (!inBounds(br, bc)) continue;
          const adj = b[br][bc];
          if (adj && adj.color !== color) {
            if (adj.shield) adj.shield = false;
            else b[br][bc] = null;
          }
        }
      }
    }
  }

  let nextChain = null;
  if (wasCapture && !shieldBlocked && !teleported) {
    const jumps = getValidMovesForBoard(b, er, ec, true);
    if (jumps.size) nextChain = [er, ec];
  }

  let nextTurn;
  if (nextChain || extraTurn) nextTurn = color;
  else nextTurn = color === "RED" ? "BLUE" : "RED";

  return { board: b, tiles: t, turn: nextTurn, chain: nextChain };
}

/* ---------- evaluation and search ---------- */

function evaluateBoard(board, aiColor) {
  let score = 0;
  for (let r = 0; r < BOARD_SIZE; r += 1) {
    for (let c = 0; c < BOARD_SIZE; c += 1) {
      const piece = board[r][c];
      if (!piece) continue;
      let val = 100;
      if (piece.king) {
        val += 65;
      } else {
        const adv = piece.color === "BLUE" ? r : BOARD_SIZE - 1 - r;
        val += adv * 4.5;
      }
      if (piece.shield) val += 35;
      if (c >= 2 && c <= 5 && r >= 2 && r <= 5) val += 6;
      if ((piece.color === "BLUE" && r === 0) || (piece.color === "RED" && r === BOARD_SIZE - 1)) {
        val += 8;
      }
      score += piece.color === aiColor ? val : -val;
    }
  }
  return score;
}

function minimax(board, tiles, depth, alpha, beta, turnColor, chainPiece, aiColor) {
  const moves = getAllMovesForColor(board, turnColor, chainPiece);
  if (depth === 0 || moves.length === 0) {
    if (moves.length === 0) {
      return [turnColor === aiColor ? -9999 : 9999, null];
    }
    return [evaluateBoard(board, aiColor), null];
  }

  const maximizing = turnColor === aiColor;
  let bestMove = moves[0];

  if (maximizing) {
    let maxEval = -Infinity;
    for (const mv of moves) {
      const step = simulateStep(board, tiles, mv[0], mv[1], mv[2], turnColor);
      const nextDepth = step.chain ? depth : depth - 1;
      const [ev] = minimax(step.board, step.tiles, nextDepth, alpha, beta, step.turn, step.chain, aiColor);
      if (ev > maxEval) {
        maxEval = ev;
        bestMove = mv;
      }
      alpha = Math.max(alpha, ev);
      if (beta <= alpha) break;
    }
    return [maxEval, bestMove];
  }

  let minEval = Infinity;
  for (const mv of moves) {
    const step = simulateStep(board, tiles, mv[0], mv[1], mv[2], turnColor);
    const nextDepth = step.chain ? depth : depth - 1;
    const [ev] = minimax(step.board, step.tiles, nextDepth, alpha, beta, step.turn, step.chain, aiColor);
    if (ev < minEval) {
      minEval = ev;
      bestMove = mv;
    }
    beta = Math.min(beta, ev);
    if (beta <= alpha) break;
  }
  return [minEval, bestMove];
}

function chooseAiMove(state, difficulty, aiColor, chainPiece) {
  const moves = getAllMovesForColor(state.board, aiColor, chainPiece);
  if (!moves.length) return null;

  const cfg = DIFFICULTY_CONFIG[difficulty] || DIFFICULTY_CONFIG.Medium;
  if (Math.random() < cfg.randomness) {
    return moves[Math.floor(Math.random() * moves.length)];
  }
  const [, chosen] = minimax(
    state.board, state.tiles, cfg.depth,
    -Infinity, Infinity, aiColor, chainPiece, aiColor
  );
  return chosen || moves[Math.floor(Math.random() * moves.length)];
}
