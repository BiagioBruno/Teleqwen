*** Settings ***
Documentation    Starting, loading and stopping Ollama.
Resource         common.resource
Test Setup       Reset Environment
Test Teardown    Stop Bot
Test Tags        scripted

*** Test Cases ***
Bot Starts Ollama And Stops It At Exit
    [Tags]    positive
    Start Bot    OLLAMA_URL=http://localhost:11434
    Local Ollama Should Be Running
    Exchange    hello    hi
    Send Signal    SIGTERM
    Bot Should Exit    0
    Local Ollama Should Not Be Running

Model Is Loaded With Its Largest Context
    [Tags]    positive
    Start Bot
    ${contexts}=    Loaded Contexts
    Should Be Equal    ${contexts}    ${{[262144]}}
    Exchange    hello    hi
    ${request}=    Last Request
    Should Be Equal As Integers    ${request}[options][num_ctx]    262144

Context Is Reduced When Memory Is Not Enough
    [Tags]    positive
    Set Ollama    memory=${70000}
    Start Bot
    ${contexts}=    Loaded Contexts
    Should Be Equal    ${contexts}    ${{[262144, 131072, 65536]}}

Configured Context And Model Are Used
    [Tags]    positive
    Start Bot    OLLAMA_NUM_CTX=32768    OLLAMA_MODEL=another-model    OLLAMA_NUM_PREDICT=50
    Exchange    hello    hi
    ${request}=    Last Request
    Should Be Equal    ${request}[model]    another-model
    Should Be Equal As Integers    ${request}[options][num_ctx]    32768
    Should Be Equal As Integers    ${request}[options][num_predict]    50

Missing Model Is Downloaded Once
    [Tags]    positive
    Set Ollama    installed=${False}
    Start Bot    OLLAMA_URL=http://localhost:11434
    Stop Bot
    Start Bot    OLLAMA_URL=http://localhost:11434
    ${count}=    Download Count
    Should Be Equal As Integers    ${count}    1

Ollama Is Started Again If It Dies
    [Tags]    positive
    Start Bot    OLLAMA_URL=http://localhost:11434
    Kill Program    /e2e/bin/ollama
    Exchange    are you there?    yes
    Local Ollama Should Be Running

Missing Ollama Is Reported
    [Tags]    negative
    Bot Should Refuse To Start    Ollama is not installed
    ...    OLLAMA_URL=http://localhost:11434    PATH=/app/.venv/bin:/usr/local/bin:/usr/bin:/bin

Ollama That Cannot Start Is Reported
    [Tags]    negative
    Bot Should Refuse To Start    Ollama did not start    OLLAMA_URL=http://localhost:11434    FAKE_OLLAMA=broken

Unreachable Remote Server Is Reported
    [Tags]    negative
    Bot Should Refuse To Start    Start it on that server    OLLAMA_URL=http://robot:1

Failed Download Is Reported
    [Tags]    negative
    Set Ollama    installed=${False}    pull_works=${False}
    Bot Should Refuse To Start    file does not exist    OLLAMA_URL=http://localhost:11434
    Local Ollama Should Not Be Running

Missing Model On A Remote Server Is Not Downloaded
    [Tags]    negative
    Set Ollama    installed=${False}
    Bot Should Refuse To Start    ollama pull qwen3.5:2b
    ${count}=    Download Count
    Should Be Equal As Integers    ${count}    0

Configured Context Is Never Reduced
    [Tags]    negative
    Set Ollama    memory=${20000}
    Bot Should Refuse To Start    try a smaller OLLAMA_NUM_CTX    OLLAMA_NUM_CTX=65536
    ${contexts}=    Loaded Contexts
    Should Be Equal    ${contexts}    ${{[65536]}}
