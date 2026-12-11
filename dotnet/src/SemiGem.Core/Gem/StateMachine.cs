namespace SemiGem.Gem;

/// <summary>非法狀態轉移；<see cref="Exception.Message"/> 為可直接顯示給操作員的原因。</summary>
public sealed class TransitionException(string machine, string state, string trigger, string reason)
    : InvalidOperationException(reason)
{
    public string Machine { get; } = machine;
    public string State { get; } = state;
    public string Trigger { get; } = trigger;
}

public readonly record struct TransitionRecord<TState, TTrigger>(
    string Machine, TState Source, TState Destination, TTrigger Trigger, DateTimeOffset Timestamp);

/// <summary>
/// 表驅動 (table-driven) 狀態機。
/// <list type="bullet">
/// <item>所有合法轉移以 (來源狀態, 觸發事件) → 目標狀態 明確列出；表外組合一律拋出 <see cref="TransitionException"/>。</item>
/// <item>以「葉狀態」作為唯一真實狀態，祖先（例如 ENABLED &gt; NOT_COMMUNICATING）以 parents 表描述，避免多變數不一致。</item>
/// <item>執行緒安全：狀態變更在內部鎖內完成；<see cref="Transitioned"/> 事件在鎖外觸發，避免 listener 造成死結。</item>
/// </list>
/// </summary>
public sealed class StateMachine<TState, TTrigger>
    where TState : struct, Enum
    where TTrigger : struct, Enum
{
    private const int HistoryLimit = 200;

    private readonly Dictionary<(TState, TTrigger), TState> _table = [];
    private readonly IReadOnlyDictionary<TState, string[]> _parents;
    private readonly Queue<TransitionRecord<TState, TTrigger>> _history = new();
    private readonly Lock _gate = new();
    private readonly TimeProvider _clock;
    private TState _state;

    public StateMachine(string name, TState initial,
        IEnumerable<(TState[] Sources, TTrigger Trigger, TState Destination)> transitions,
        IReadOnlyDictionary<TState, string[]>? parents = null,
        TimeProvider? clock = null)
    {
        Name = name;
        _state = initial;
        _parents = parents ?? new Dictionary<TState, string[]>();
        _clock = clock ?? TimeProvider.System;
        foreach (var (sources, trigger, dest) in transitions)
        {
            foreach (var src in sources)
            {
                if (!_table.TryAdd((src, trigger), dest))
                    throw new ArgumentException($"duplicate transition ({src}, {trigger})");
            }
        }
    }

    public string Name { get; }

    /// <summary>每次成功轉移後觸發（用於上報 CEID、推播 UI、寫入稽核紀錄）。</summary>
    public event Action<StateMachine<TState, TTrigger>, TransitionRecord<TState, TTrigger>>? Transitioned;

    public TState State
    {
        get { lock (_gate) return _state; }
    }

    public bool CanFire(TTrigger trigger)
    {
        lock (_gate) return _table.ContainsKey((_state, trigger));
    }

    public IReadOnlyList<TTrigger> AllowedTriggers()
    {
        lock (_gate) return AllowedTriggersUnsafe();
    }

    private List<TTrigger> AllowedTriggersUnsafe() =>
        [.. _table.Keys.Where(k => EqualityComparer<TState>.Default.Equals(k.Item1, _state))
            .Select(k => k.Item2).OrderBy(t => t.ToString(), StringComparer.Ordinal)];

    /// <summary>觸發轉移；非法時拋出 <see cref="TransitionException"/>，狀態保持不變。</summary>
    public TState Fire(TTrigger trigger)
    {
        TransitionRecord<TState, TTrigger> record;
        lock (_gate)
        {
            if (!_table.TryGetValue((_state, trigger), out var dest))
            {
                var allowed = AllowedTriggersUnsafe();
                var list = allowed.Count == 0 ? "(none)" : string.Join(", ", allowed);
                throw new TransitionException(Name, _state.ToString(), trigger.ToString(),
                    $"{Name} 狀態機：{_state} 不接受 '{trigger}'（允許：{list}）");
            }
            record = new(Name, _state, dest, trigger, _clock.GetUtcNow());
            _state = dest;
            _history.Enqueue(record);
            while (_history.Count > HistoryLimit) _history.Dequeue();
        }
        Transitioned?.Invoke(this, record);
        return record.Destination;
    }

    /// <summary>不拋例外的版本，適合 Handler 依結果回覆 ACK 代碼。</summary>
    public bool TryFire(TTrigger trigger, out string? reason)
    {
        try
        {
            Fire(trigger);
            reason = null;
            return true;
        }
        catch (TransitionException ex)
        {
            reason = ex.Message;
            return false;
        }
    }

    /// <summary>階層路徑，例如 [ENABLED, NOT_COMMUNICATING, WAIT_CRA]。</summary>
    public IReadOnlyList<string> Path()
    {
        var state = State;
        return [.. _parents.TryGetValue(state, out var p) ? p : [], state.ToString()];
    }

    public IReadOnlyList<TransitionRecord<TState, TTrigger>> History
    {
        get { lock (_gate) return [.. _history]; }
    }

    public IReadOnlyList<(TState From, TTrigger Trigger, TState To)> Edges =>
        [.. _table.Select(kv => (kv.Key.Item1, kv.Key.Item2, kv.Value))];
}
