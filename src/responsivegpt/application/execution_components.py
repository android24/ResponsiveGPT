"""Run-bound component construction. Offline engineering is the only CLI mode."""
from pathlib import Path
from ..infrastructure.request_ledger import RequestLedger
from ..infrastructure.llm_jiekou import JiekouChatModel
from ..infrastructure.embed_ollama import OllamaEmbedder
from ..infrastructure.contract_transport import ContractTransport
from ..infrastructure.knowledge_base import KnowledgeBase
from ..infrastructure.kb_seed import default_kb_docs
from ..infrastructure.hybrid_retriever import HybridRetriever
from ..infrastructure.profile_repo import JsonProfileRepository,default_profile
from ..infrastructure.atomic_io import atomic_json
from ..infrastructure.state_store import StateStore
from ..rag.rag_orchestrator import RAGOrchestrator
from .runtime_resources import RunCacheBudget
from .planning_service import PlanningService
from .preference_reasoning import PreferenceReasoner
from .preference_committer import PreferenceCommitter
from .preference_session import PreferenceSession
from .service import ResponsiveGPTService
from .trigger_manager import TriggerManager
from .layered_profile_learner import LayeredProfileLearner
from .slow_tasks import SlowTaskStore


def model_components(root,run_id,identity_hash,config,*,role,fault=None):
    root=Path(root)
    cloud=config['inference_mode']=='cloud_pilot'
    if cloud:
        from .cloud_pilot import cloud_settings,CloudRequestGuard,CloudChatModel
        binding=config['cloud_binding']
        expected=Path(binding['authorization_path']).resolve().parent/'runs'/binding['run_slot']
        if root.resolve()!=expected:raise PermissionError('Cloud authorization is bound to one owned run directory per slot')
        env,settings=cloud_settings(config)
        fault=CloudRequestGuard(root,config,role=role,fault=fault)
    ledger=RequestLedger(root/'requests.sqlite',run_id=run_id,identity_hash=identity_hash,run_limits=config['run_limits'],fault=fault)
    budget=RunCacheBudget(root/'private_cache'/role,max_entries=128)
    if cloud:
        b=config['cloud_binding'];transport=None
        cls=CloudChatModel;options={}
        if 'backbone_profile' in b:
            from .cloud_backbone_model import ProfiledCloudChatModel
            cls=ProfiledCloudChatModel;options['backbone_profile']=b['backbone_profile']
        model=cls(**settings,**options,primary_model=b['chat_model'],fallback_model=None,max_retries=0,
            max_completion_tokens=b['max_completion_tokens'],timeout_s=b['timeout_s'],cache_dir=str(budget.root/'llm'),request_ledger=ledger)
    else:
        transport=ContractTransport(root,bias=config.get('fixture_bias',0.),fault=fault)
        model=JiekouChatModel(api_key='synthetic-only',base_url='https://fixture.invalid',primary_model='contract-local-v1',
            fallback_model=None,max_retries=0,max_completion_tokens=2048,cache_dir=str(budget.root/'llm'),request_ledger=ledger)
        from types import SimpleNamespace
        model.client=SimpleNamespace(base_url='https://fixture.invalid',chat=SimpleNamespace(completions=SimpleNamespace(create=transport.chat)))
    model.cache.budget=budget
    planning=PlanningService(model,cache_dir=str(budget.root/'planning'));planning.cache.budget=budget
    reasoner=PreferenceReasoner(model,mode=config['reasoning_mode'])
    return model,planning,reasoner,ledger,budget,transport


def build_execution_session(root,owned,config,*,create=False,fault=None):
    root=Path(root)
    model,planning,reasoner,ledger,budget,transport=model_components(root,owned.run_id,owned.identity_hash,config,role='fast',fault=fault)
    cloud=config['inference_mode']=='cloud_pilot'
    if cloud:
        from .cloud_pilot import cloud_settings
        env,_=cloud_settings(config)
    embedder=OllamaEmbedder(base_url=env.get('OLLAMA_BASE_URL','http://localhost:11434') if cloud else 'https://fixture.invalid',
        model=config['cloud_binding']['embedding_model'] if cloud else 'contract-embedding-v1',max_retries=0,
        cache_dir=str(budget.root/'embedding'),cache_budget=budget,request_ledger=ledger,durable_reuse=True)
    if not cloud:embedder.session=type('FixtureEmbeddingClient',(),{'post':staticmethod(transport.embedding)})()
    retriever=HybridRetriever(KnowledgeBase(default_kb_docs()),embedder)
    template=root/'bootstrap_profile.json'
    if create:atomic_json(template,default_profile())
    repo=JsonProfileRepository(template_path=str(template),runtime_path=str(root/'legacy_profile_readonly.json'),auto_init=create)
    repo.read_only=True
    service=ResponsiveGPTService(retriever,model,repo,TriggerManager(),LayeredProfileLearner())
    service.cache_namespace={'user_id':'typed_execution','protocol':'responsivegpt_execution_w6_v1','knowledge_hash':retriever.retrieval_fingerprint}
    rag=RAGOrchestrator(retriever,cache_dir=str(budget.root/'rag'),top_k=4);rag.cache.budget=budget
    store=StateStore(root/'preferences.sqlite',run_id=owned.run_id,create=create)
    if create:
        writer=PreferenceCommitter(store,protocol='adaptation' if config['protocol']=='frozen_evaluation' else config['protocol'],rule=config['update_rule'])
        for user in config['users']:writer.initialize(user,values=config.get('initial_preferences',{}).get(user))
    if config['protocol']=='frozen_evaluation':store=StateStore(store.path,run_id=owned.run_id,read_only=True)
    writer=PreferenceCommitter(store,protocol=config['protocol'],rule=config['update_rule'])
    if fault is not None:writer.fault=fault
    inbox=SlowTaskStore(root/'slow.sqlite',run_id=owned.run_id,method_identity={'identity_hash':owned.identity_hash,'source_protocol':'responsivegpt_execution_w6_v1'},create=create)
    session=PreferenceSession(writer,service,planning,rag,slow_tasks=inbox)
    return session,ledger,budget
