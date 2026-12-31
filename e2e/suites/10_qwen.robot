*** Settings ***
Documentation    The same features with the real Qwen. The text of a reply changes every time,
...              so the tests check the tools used and the saved data.
Resource         common.resource
Test Setup       Start With Real Qwen
Test Teardown    Stop Bot
Test Tags        qwen

*** Variables ***
${WAIT}    180

*** Test Cases ***
Simple Question Is Answered
    [Tags]    positive
    Send Message    Quanto fa 2 + 2? Rispondi solo con il numero.
    Reply Should Contain    4    timeout=${WAIT}

Date Comes From The Tool
    [Tags]    positive    time
    Send Message    Che giorno della settimana è oggi?
    ${reply}=    Wait For Reply    timeout=${WAIT}
    Tool Should Have Been Used    current_time
    ${today}=    Evaluate    ['luned','marted','mercoled','gioved','venerd','sabato','domenica'][datetime.datetime.now(zoneinfo.ZoneInfo('Europe/Rome')).weekday()]    modules=datetime,zoneinfo
    Should Contain    ${reply}    ${today}    ignore_case=True

Earlier Message Is Remembered
    [Documentation]    Qwen 2B sometimes ignores an earlier message even if it receives it (about 1 time
    ...                in 10), so two correct answers out of three are enough. The scripted tests check
    ...                that the conversation is always sent.
    [Tags]    positive
    ${correct}=    Set Variable    ${0}
    FOR    ${fact}    ${question}    ${answer}    IN
    ...    Il mio colore preferito è il verde.    Qual è il mio colore preferito?    verde
    ...    Mia sorella si chiama Giulia.    Come si chiama mia sorella?    Giulia
    ...    Il mio gatto si chiama Pallino.    Come si chiama il mio gatto?    Pallino
        Send Message    ${fact}
        Wait For Reply    timeout=${WAIT}
        Send Message    ${question}
        ${reply}=    Wait For Reply    timeout=${WAIT}
        ${correct}=    Evaluate    $correct + ($answer.lower() in $reply.lower())
        Send Message    /clear
        Reply Should Contain    Context cleared
    END
    Should Be True    ${correct} >= 2

Cleared Conversation Is Forgotten
    [Tags]    negative
    Send Message    Il mio gatto si chiama Pallino.
    Wait For Reply    timeout=${WAIT}
    Send Message    /clear
    Reply Should Contain    Context cleared
    Send Message    Come si chiama il mio gatto?
    ${reply}=    Wait For Reply    timeout=${WAIT}
    Should Not Contain    ${reply}    Pallino    ignore_case=True

Note Is Saved, Found And Deleted
    [Tags]    positive    notes
    Send Message    Ricordati che il mio dentista si chiama Rossi.
    Wait For Reply    timeout=${WAIT}
    ${notes}=    Saved Notes
    Should Contain    ${{' '.join($notes)}}    Rossi
    Send Message    /clear
    Reply Should Contain    Context cleared
    Send Message    Cerca nelle mie note: come si chiama il mio dentista?
    Reply Should Contain    Rossi    timeout=${WAIT}
    Tool Should Have Been Used    search_notes
    Send Message    Cancella la nota sul dentista.
    Wait For Reply    timeout=${WAIT}
    ${notes}=    Saved Notes
    Should Be Empty    ${notes}

Web Search Is Used
    [Tags]    positive    internet
    Send Message    Cerca sul web le previsioni meteo di domani a Roma.
    Wait For Reply    timeout=${WAIT}
    Tool Should Have Been Used    web_search

Nothing Is Saved Without A Request
    [Tags]    negative    notes
    Send Message    Ciao! Come va?
    Wait For Reply    timeout=${WAIT}
    ${notes}=    Saved Notes
    Should Be Empty    ${notes}

Missing Note Does Not Delete Another One
    [Tags]    negative    notes
    Send Message    Ricordati che la caldaia è stata controllata a novembre.
    Wait For Reply    timeout=${WAIT}
    Send Message    Cancella la nota sul dentista.
    Wait For Reply    timeout=${WAIT}
    ${notes}=    Saved Notes
    Should Contain    ${{' '.join($notes)}}    caldaia

*** Keywords ***
Start With Real Qwen
    Reset Environment
    Start Bot    OLLAMA_URL=http://host.docker.internal:11434    OLLAMA_MODEL=%{OLLAMA_MODEL}    TELEQWEN_MCP_CONFIG=mcp.json
    Log Should Contain    MCP server connected: web    timeout=30

Tool Should Have Been Used
    [Arguments]    ${tool}
    ${used}=    Used Tools
    Should Contain    ${used}    ${tool}
